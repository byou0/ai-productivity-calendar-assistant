"""JWT-protected Calendar APIs and narrowly scoped browser OAuth continuation."""
from typing import Annotated
from uuid import UUID
from datetime import datetime
from urllib.parse import urlparse
from fastapi import APIRouter,Depends,Request,Response,Query,Cookie,Header
from fastapi.responses import RedirectResponse,HTMLResponse
from pydantic import BaseModel,Field,ConfigDict
import json,os,secrets
from backend.postgres.calendar_repository import CalendarRepository
from backend.auth import CurrentUser,verify_access_token
from backend.postgres import calendar as binding
from backend.services import calendar as service,calendar_auth as auth
from backend.services.calendar_errors import CalendarFailure
from backend.calendar_schemas import (AuthorizationStart,CalendarClientConfig,ConnectionStatus,DisconnectResult,CalendarPage,CalendarSelection,PreferredCalendarRead,EventPage,EventRead,EventCreate,EventUpdate,Identifier,DeletedEventRead)
from backend.api.calendar import RequestKey,Version,CalendarID

COOKIE='dehaze_calendar_oauth'

class AuthorizationStartRead(AuthorizationStart):
    browser_challenge:str

class BrowserStart(BaseModel):
    model_config=ConfigDict(extra='forbid')
    ticket:str=Field(min_length=1,max_length=8192)
    browser_challenge:str=Field(min_length=32,max_length=512)


def secure_headers(response):
    response.headers['Cache-Control']='no-store'
    response.headers['Referrer-Policy']='no-referrer'


def router(verifier,database):
    routes=APIRouter(prefix='/calendar',tags=['Google Calendar'])
    async def account(request:Request,account_id:str,user=Depends(verifier),pool=Depends(database)):
        if account_id!=str(user.id): raise CalendarFailure(403,'calendar_owner_mismatch','This Calendar account is not available to the authenticated user.')
        with binding.scope(pool,user):
            config=auth.settings(); backend=binding.origin(config.redirect_uri)
            allowed={entry.strip().rstrip('/') for entry in __import__('os').getenv('CORS_ALLOWED_ORIGINS','http://localhost:5173').split(',')}|{backend}
            if request.headers.get('origin') and request.headers['origin'] not in allowed: raise CalendarFailure(403,'untrusted_origin','Untrusted Calendar request origin.')
            if request.method not in ('GET','HEAD','OPTIONS') and request.headers.get('x-dehaze-calendar')!='1': raise CalendarFailure(403,'calendar_header_required','Calendar mutations require X-Dehaze-Calendar: 1.')
            yield account_id
    Account=Annotated[str,Depends(account)]
    @routes.get('/config',response_model=CalendarClientConfig)
    def config(user=Depends(verifier)):
        return {'account_id':str(user.id),'oauth_callback_uri':binding.settings(user).redirect_uri,'local_development_only':False}
    @routes.get('/accounts/{account_id}/connection',response_model=ConnectionStatus)
    def status(account_id:Account): return {**auth.status(account_id),'local_development_only':False}
    @routes.post('/accounts/{account_id}/connect',response_model=AuthorizationStartRead)
    def connect(request:Request,account_id:Account,response:Response,user=Depends(verifier),pool=Depends(database)):
        binding.return_url()  # Validate the fixed return target before starting OAuth.
        secure_headers(response)
        frontend=request.headers.get('origin') or os.getenv('CORS_ALLOWED_ORIGINS','http://localhost:5173').split(',')[0].strip()
        url,challenge=binding.start(pool,user,frontend)
        return {'authorization_url':url,'browser_challenge':challenge}
    @routes.get('/oauth/start')
    def begin(ticket:str=Query(min_length=1,max_length=8192)):
        config=binding.ticket_settings();payload=binding.unseal(config,ticket,'start')
        parsed=urlparse(payload['url'])
        if parsed.scheme!='https' or parsed.hostname!='accounts.google.com': raise CalendarFailure(400,'invalid_oauth_state','Invalid authorization destination.')
        nonce=secrets.token_urlsafe(24)
        script="""const expected=FRONTEND;let sent=false;
window.addEventListener('message',async e=>{
 if(sent||e.source!==window.opener||e.origin!==expected||e.data?.type!=='dehaze-calendar-browser'||typeof e.data.challenge!=='string')return;
 sent=true;
 try{
 const r=await fetch(START_PATH,{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json'},body:JSON.stringify({ticket:TICKET,browser_challenge:e.data.challenge})});
 const body=await r.json();if(!r.ok)throw Error();location.replace(body.authorization_url);
 }catch{document.getElementById('status').textContent='Authorization could not start. Close this window and connect again.';}
});
if(window.opener)window.opener.postMessage({type:'dehaze-calendar-ready'},expected);
else document.getElementById('status').textContent='Open Calendar authorization from the application.';
""".replace('START_PATH',json.dumps(binding.oauth_path(config,'start'))).replace('FRONTEND',json.dumps(payload['frontend_origin'])).replace('TICKET',json.dumps(ticket))
        response=HTMLResponse('<!doctype html><title>Connect Google Calendar</title><p id="status">Starting Calendar authorization...</p><script nonce="'+nonce+'">'+script+'</script>')
        response.headers['Content-Security-Policy']="default-src 'none'; script-src 'nonce-"+nonce+"'; connect-src 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'"
        secure_headers(response);return response
    @routes.post('/oauth/start',response_model=AuthorizationStart)
    def complete_browser_start(request:Request,body:BrowserStart,response:Response,pool=Depends(database)):
        config=binding.ticket_settings();payload=binding.unseal(config,body.ticket,'start')
        if request.headers.get('origin')!=binding.origin(config.redirect_uri):raise CalendarFailure(403,'untrusted_origin','Browser authorization must be completed on the backend origin.')
        user=CurrentUser(UUID(payload['owner']))
        authorization=request.headers.get('authorization')
        if authorization:
            scheme,_,token=authorization.partition(' ')
            if scheme.lower()!='bearer' or verify_access_token(token).id!=user.id: raise CalendarFailure(403,'calendar_owner_mismatch','This authorization was initiated by another user.')
        from urllib.parse import parse_qs
        state=parse_qs(urlparse(payload['url']).query).get('state',[''])[0]
        row=CalendarRepository(pool,user).consume_oauth(auth.digest(state),auth.digest(body.browser_challenge),consume=False)
        if not row:raise CalendarFailure(400,'invalid_oauth_state','The authorization browser challenge is invalid or expired.')
        cookie=binding.seal(config,{'kind':'callback','owner':payload['owner'],'browser':body.browser_challenge})
        response.set_cookie(COOKIE,cookie,max_age=600,httponly=True,secure=urlparse(config.redirect_uri).scheme=='https',samesite='lax',path=binding.oauth_path(config,'callback'))
        secure_headers(response);return {'authorization_url':payload['url']}
    @routes.get('/oauth/callback')
    def callback(request:Request,state:str=Query(min_length=1,max_length=512),code:str|None=Query(default=None,max_length=4096),error:str|None=Query(default=None,max_length=256),dehaze_calendar_oauth:Annotated[str|None,Cookie()]=None,pool=Depends(database)):
        payload=binding.unseal(binding.ticket_settings(),dehaze_calendar_oauth or '', 'callback')
        user=CurrentUser(UUID(payload['owner']))
        authorization=request.headers.get('authorization')
        if authorization:
            scheme,_,token=authorization.partition(' ')
            if scheme.lower()!='bearer' or verify_access_token(token).id!=user.id: raise CalendarFailure(403,'calendar_owner_mismatch','This callback belongs to another initiating user.')
        with binding.scope(pool,user): result={**auth.callback(state,payload['browser'],code,error),'local_development_only':False}
        target=binding.return_url()
        if target: response=RedirectResponse(target,status_code=303)
        else:
            from fastapi.responses import JSONResponse
            response=JSONResponse(result)
        config=binding.settings(user)
        response.delete_cookie(COOKIE,path=binding.oauth_path(config,'callback'),secure=urlparse(config.redirect_uri).scheme=='https',samesite='lax')
        secure_headers(response);return response
    @routes.delete('/accounts/{account_id}/connection',response_model=DisconnectResult)
    def disconnect(account_id:Account):return auth.disconnect(account_id)
    @routes.get('/accounts/{account_id}/calendars',response_model=CalendarPage)
    def calendars(account_id:Account,page_size:int=Query(default=50,ge=1,le=100),page_token:str|None=Query(default=None,max_length=4096)):
        return service.list_calendars(account_id,page_size,page_token)
    @routes.put('/accounts/{account_id}/preferred-calendar',response_model=PreferredCalendarRead)
    def preferred(account_id:Account,body:CalendarSelection):return service.select_calendar(account_id,body.calendar_id)
    @routes.get('/accounts/{account_id}/events',response_model=EventPage)
    def events(account_id:Account,start:datetime,end:datetime,calendar_id:CalendarID=None,page_size:int=Query(default=50,ge=1,le=100),page_token:str|None=Query(default=None,max_length=4096)):
        return service.list_events(account_id,start,end,calendar_id,page_size,page_token)
    @routes.get('/accounts/{account_id}/events/{event_id}',response_model=EventRead)
    def event(account_id:Account,event_id:Identifier,calendar_id:CalendarID=None):return service.get_event(account_id,event_id,calendar_id)
    @routes.post('/accounts/{account_id}/events',response_model=EventRead,status_code=201)
    def create(account_id:Account,body:EventCreate,idempotency_key:RequestKey,calendar_id:CalendarID=None):return service.write(account_id,'create',idempotency_key,body.model_dump(mode='json'),calendar_id=calendar_id)
    @routes.patch('/accounts/{account_id}/events/{event_id}',response_model=EventRead)
    def update(account_id:Account,event_id:Identifier,body:EventUpdate,idempotency_key:RequestKey,if_match:Version,calendar_id:CalendarID=None):return service.write(account_id,'update',idempotency_key,body.model_dump(mode='json',exclude_unset=True),event_id,if_match,calendar_id)
    @routes.delete('/accounts/{account_id}/events/{event_id}',response_model=DeletedEventRead)
    def delete(account_id:Account,event_id:Identifier,idempotency_key:RequestKey,if_match:Version,calendar_id:CalendarID=None):return service.write(account_id,'delete',idempotency_key,event_id=event_id,etag=if_match,calendar_id=calendar_id)
    return routes

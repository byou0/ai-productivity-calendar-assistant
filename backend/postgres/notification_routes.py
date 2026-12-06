"""Existing notification HTTP contracts, authenticated and owner-scoped."""
from fastapi import APIRouter,Depends,Query,Response,HTTPException
from backend.notification_schemas import RuleCreate,RuleUpdate,ReadUpdate,BrowserClaim
from backend.postgres import notifications as service
from backend.services.records import RecordConflict


def router(verifier,database):
    routes=APIRouter(prefix='/notifications',tags=['notifications'])
    def call(function,*args):
        try: return function(*args)
        except (RecordConflict,ValueError) as error: raise HTTPException(409,str(error)) from None
    @routes.get('')
    def inbox(limit:int=Query(30,ge=1,le=100),offset:int=Query(0,ge=0,le=5000),user=Depends(verifier),pool=Depends(database)):
        return call(service.inbox,pool,user,limit,offset)
    @routes.get('/rules')
    def rules(source_kind:str|None=None,source_id:str|None=None,calendar_id:str|None=None,offset:int=Query(0,ge=0,le=5000),user=Depends(verifier),pool=Depends(database)):
        return call(service.rules,pool,user,source_kind,source_id,calendar_id,offset)
    @routes.post('/rules',status_code=201)
    def create(body:RuleCreate,user=Depends(verifier),pool=Depends(database)):
        return call(service.create_rule,pool,user,body)
    @routes.patch('/rules/{ident}')
    def update(ident:str,body:RuleUpdate,user=Depends(verifier),pool=Depends(database)):
        return call(service.update_rule,pool,user,ident,body)
    @routes.patch('/{ident}/read',status_code=204)
    def read(ident:str,body:ReadUpdate,user=Depends(verifier),pool=Depends(database)):
        call(service.set_read,pool,user,ident,body.read);return Response(status_code=204)
    @routes.delete('/{ident}',status_code=204)
    def dismiss(ident:str,user=Depends(verifier),pool=Depends(database)):
        call(service.dismiss,pool,user,ident);return Response(status_code=204)
    @routes.get('/{ident}/target')
    def target(ident:str,user=Depends(verifier),pool=Depends(database)):
        return call(service.target,pool,user,ident)
    @routes.post('/browser-claims')
    def claims(body:BrowserClaim,user=Depends(verifier),pool=Depends(database)):
        return call(service.claim_browser,pool,user,body.device_id,body.since)
    return routes

import { useCallback, useEffect, useRef, useState } from 'react'
import { api } from '../api/client'
import { bindChatState } from '../utils/chat'
import { applyPreferences, defaults, clearAccountPreferences } from './state'

export function usePreferences() {
  const [storage] = useState(bindChatState)
  const [saved, setSaved] = useState(() => ({ values:{...defaults,...storage.read('preferences',{})}, revision:0 }))
  const [loading,setLoading] = useState(true)
  const [available,setAvailable] = useState(false)
  const [error,setError] = useState('')
  const lock=useRef(false), sequence=useRef(0), revision=useRef(0), lastRead=useRef(0)
  const reload=useCallback(async (signal) => {
    const request=++sequence.current
    try {
      const result=await api.settings(signal)
      if(!storage.active() || signal?.aborted || request!==sequence.current || result.revision<revision.current) return null
      const next={...result,values:{...defaults,...result.values}}
      revision.current=next.revision;lastRead.current=Date.now()
      setSaved(next);storage.write('preferences',next.values);setError('');setLoading(false);setAvailable(true)
      return next
    } catch(failure) {
      if(storage.active() && !signal?.aborted && request===sequence.current && failure.name!=='AbortError') {setError(failure.message);setLoading(false)}
      throw failure
    }
  },[storage])
  useEffect(()=>{const controller=new AbortController();Promise.resolve().then(()=>{if(!controller.signal.aborted)return reload(controller.signal)}).catch(()=>{});return()=>controller.abort()},[reload])
  useEffect(()=>{
    let controller
    const refresh=()=>{
      if(document.hidden || lock.current || Date.now()-lastRead.current<15000) return
      controller?.abort();controller=new AbortController()
      reload(controller.signal).catch(()=>{})
    }
    window.addEventListener('focus',refresh);document.addEventListener('visibilitychange',refresh)
    return()=>{controller?.abort();window.removeEventListener('focus',refresh);document.removeEventListener('visibilitychange',refresh)}
  },[reload])
  useEffect(()=>{
    applyPreferences(saved.values)
    const media=matchMedia('(prefers-color-scheme: dark)')
    const update=()=>applyPreferences(saved.values)
    media.addEventListener('change',update)
    return()=>media.removeEventListener('change',update)
  },[saved.values])
  useEffect(()=>()=>clearAccountPreferences(),[])
  const save=async(values,expected=saved.revision)=>{
    if(lock.current) return null
    lock.current=true;++sequence.current
    try {
      const result=await api.saveSettings({...values,expected_revision:expected})
      if(!storage.active())return null
      const next={...result,values:{...defaults,...result.values}}
      revision.current=next.revision;lastRead.current=Date.now()
      setSaved(next);storage.write('preferences',next.values);setError('');setAvailable(true);return next
    } finally {lock.current=false}
  }
  return {saved,loading,available,error,reload,save}
}

"""Read-only, credential-scoped model catalog for the authenticated dashboard."""
import asyncio,hashlib,logging,threading,time
from ai_backend_settings import API_DEFAULTS,OLLAMA_KEY,credentials,config,api_provider,ollama_url,require_ollama_lan

_models_lock=threading.Lock()
_models_cache={}

def _record(item):
 if isinstance(item,dict):return item
 if callable(getattr(item,'model_dump',None)):return item.model_dump()
 return getattr(item,'__dict__',{})
def _candidate(item,provider=None):
 import re
 data=_record(item)
 if not isinstance(data,dict):return None
 name=data.get('id')
 if not isinstance(name,str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.:/-]{0,99}' if provider=='ollama' else r'[A-Za-z0-9][A-Za-z0-9_.:-]{0,99}',name):return None
 inputs=data.get('input_modalities');outputs=data.get('output_modalities')
 if isinstance(inputs,list) and 'text' not in inputs or isinstance(outputs,list) and 'text' not in outputs:return None
 confirmed=isinstance(inputs,list) and 'text' in inputs and isinstance(outputs,list) and 'text' in outputs
 # Exclude known non-text tasks, not particular model generations or price tiers.
 blocked=r'(?:^|[-_:])(?:whisper|tts|audio|realtime|transcribe|transcription|embed|embedding|embeddings|moderation|image|dall|sora|search|deep-research)(?:[-_:]|$)'
 if not confirmed and re.search(blocked,name,re.I):return None
 return name

def available_models(root,key=None,provider=None,base_url=None):
 provider=provider or api_provider(config(root)['backend'])
 if provider not in API_DEFAULTS:raise ValueError('Nieprawidłowy dostawca API.')
 if provider=='ollama':
  if key or base_url is not None and (not isinstance(base_url,str) or len(base_url)>2048):raise ValueError('Nieprawidłowe żądanie listy modeli.')
  saved=config(root,provider)['base_url'];base_url=ollama_url(base_url) if base_url else saved
  if not base_url:raise ValueError('Podaj adres serwera Ollama.')
  require_ollama_lan(root,base_url);key=OLLAMA_KEY;draft=base_url!=saved
 elif base_url is not None:raise ValueError('Nieprawidłowe żądanie listy modeli.')
 else:key=key or credentials(root,provider);draft=key!=credentials(root,provider)
 if provider!='ollama' and (not isinstance(key,str) or not key.startswith('sk-') or len(key)<20 or len(key)>2048 or any(ord(c)<33 for c in key)):raise ValueError('Podaj poprawny klucz API wybranego dostawcy.')
 identity=hashlib.sha256((provider+'|'+key+'|'+(base_url or '')).encode()).hexdigest()
 with _models_lock:
  cached=_models_cache.get(identity)
  if cached and time.monotonic()-cached[0]<300:return {'models':cached[1]}
 async def fetch():
  from openai import AsyncOpenAI
  from openai_api_backend import client_options
  import httpx
  for name in ('httpx','httpcore'):logging.getLogger(name).setLevel(logging.CRITICAL)
  async with AsyncOpenAI(api_key=key,**client_options(provider,base_url),max_retries=0,timeout=10,http_client=httpx.AsyncClient(trust_env=False)) as client:
   page=await client.models.list();names=set();pages=0
   while True:
    pages+=1
    if pages>20:raise ValueError('Model catalog exceeds pagination limit')
    for item in page.data:
     name=_candidate(item,provider)
     if name and (provider!='deepseek' or name.startswith('deepseek-')):names.add(name)
    if not callable(getattr(page,'has_next_page',None)) or not page.has_next_page():break
    page=await page.get_next_page()
  return sorted(names)

 try:names=asyncio.run(fetch())
 except Exception as error:
  from api_provider_errors import classify,message,record
  if not draft:record(root,provider,classify(error,provider),expected_key=key)
  if classify(error,provider)['error_code']!='api_error':raise ValueError(message(error,provider)) from None
  if type(error).__name__=='AuthenticationError':raise ValueError('Klucz API wybranego dostawcy został odrzucony.') from None
  raise ValueError('Nie udało się pobrać listy modeli wybranego dostawcy API.') from None
 with _models_lock:
  expired=[key for key,(checked,_) in _models_cache.items() if time.monotonic()-checked>=300]
  for key in expired:_models_cache.pop(key,None)
  if len(_models_cache)>=32:_models_cache.pop(min(_models_cache,key=lambda key:_models_cache[key][0]))
  _models_cache[identity]=(time.monotonic(),names)
 return {'models':names}

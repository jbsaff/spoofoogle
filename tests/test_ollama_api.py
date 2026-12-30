"""Ollama adapter checks against a loopback fixture: no external traffic or home actions."""
import json,os,tempfile,threading,unittest
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock,patch
import ai_backend_settings as settings
import api_model_catalog as catalog
import api_provider_errors as errors
import openai_api_backend as api
from egress_policy import EgressPolicy
from test_openai_api import response,result,stats,tool

NETWORK={'interface':'eth0','local_ip':'192.168.50.20','subnet':'192.168.50.0/24','router_ip':'192.168.50.1','router_mac':'02:00:00:00:00:01'}

class OllamaFixture(BaseHTTPRequestHandler):
 """The subset of Ollama's OpenAI-compatible API that the adapter uses."""
 def log_message(self,*args):pass
 def reply(self,status,value):
  data=json.dumps(value).encode();self.send_response(status);self.send_header('Content-Type','application/json');self.send_header('Content-Length',str(len(data)));self.end_headers();self.wfile.write(data)
 def do_GET(self):
  self.server.requests.append((self.path,None))
  self.reply(200,{'object':'list','data':[{'id':name,'object':'model','created':1,'owned_by':'library'} for name in ('qwen3.5:4b','hf.co/example/model:Q4_K_M','nomic-embed-text:latest')]})
 def do_POST(self):
  body=json.loads(self.rfile.read(int(self.headers['Content-Length'])));self.server.requests.append((self.path,body))
  if body['model']!='qwen3.5:4b':return self.reply(404,{'error':{'message':'synthetic-private','type':'not_found_error','param':None,'code':None}})
  if any(item.get('type')=='function_call_output' for item in body['input']):
   output=[{'id':'msg_1','type':'message','status':'completed','role':'assistant','content':[{'type':'output_text','text':'Done.','annotations':[]}]}]
  else:output=[{'id':'rs_1','type':'reasoning','summary':[{'type':'summary_text','text':'Synthetic'}],'encrypted_content':'Synthetic'},{'id':'fc_1','type':'function_call','status':'completed','call_id':'call_1','name':'ha_call_service','arguments':'{"entity_id":"light.synthetic"}'}]
  self.reply(200,{'id':'resp_1','object':'response','created_at':1,'status':'completed','model':body['model'],'output':output,'parallel_tool_calls':True,'tool_choice':'auto','tools':[],
   'usage':{'input_tokens':3,'output_tokens':2,'total_tokens':5,'input_tokens_details':{'cached_tokens':0},'output_tokens_details':{'reasoning_tokens':0}}})

class OllamaCase(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.root=Path(self.tmp.name)/'app';self.root.mkdir()
  for item in (patch.dict(os.environ,{},clear=True),patch.object(settings,'mcp_connection',side_effect=ValueError)):item.start();self.addCleanup(item.stop)
  self.server=ThreadingHTTPServer(('127.0.0.1',0),OllamaFixture);self.server.requests=[]
  threading.Thread(target=self.server.serve_forever,daemon=True).start();self.addCleanup(self.server.server_close);self.addCleanup(self.server.shutdown)
  self.url='http://127.0.0.1:'+str(self.server.server_port);catalog._models_cache.clear()
 def save(self,**changes):return settings.save(self.root,{'expected_revision':settings.public_state(self.root)['revision'],**changes})

class OllamaSettingsTests(OllamaCase):
 def test_addresses_are_normalized_or_rejected(self):
  for value,expected in [('192.168.50.10','http://192.168.50.10:11434'),(' http://192.168.50.10/ ','http://192.168.50.10:11434'),('tower:8080','http://tower:8080'),
   ('http://tower.local:11434/v1/','http://tower.local:11434'),('https://ollama.lan','https://ollama.lan'),('http://ollama.lan:80','http://ollama.lan:80')]:
   with self.subTest(value=value):self.assertEqual(settings.ollama_url(value),expected)
  for value in ('','ftp://tower','http://user:pass@tower','http://tower/other','http://tower?x=1','http://tower:99999','two words'):
   with self.subTest(value=value),self.assertRaises(ValueError):settings.ollama_url(value)
 def test_save_checks_the_server_and_needs_no_key(self):
  state=self.save(backend='ollama',base_url=self.url,web_search=True)
  self.assertEqual((state['backend'],state['model'],state['web_search'],state['base_url']),('ollama','qwen3.5:4b',False,self.url))
  self.assertTrue(state['connection_check']['ok']);self.assertEqual(self.server.requests,[('/v1/models',None)])
  profile=state['providers']['ollama'];self.assertTrue(profile['api_key_configured']);self.assertFalse(profile['api_key_saved']);self.assertIsNone(profile['api_key_source'])
  self.assertNotIn('base_url',state['providers']['openai']);self.assertEqual(settings.secret(self.root),{})
  from installation_wizard import ai_ready
  self.assertTrue(ai_ready(self.root))
  self.assertEqual(self.save(backend='ollama')['base_url'],self.url,'an empty field keeps the saved address')
  path=self.root/'assistant_backend.json';raw=json.loads(path.read_text());raw['ollama']['base_url']='http://127.0.0.1:1';path.write_text(json.dumps(raw))
  self.assertFalse(settings.public_state(self.root)['connection_check']['ok'],'a check belongs to one server address')
 def test_missing_address_model_and_keys_are_rejected_without_changing_the_backend(self):
  for changes in ({},{'base_url':self.url,'model':'not-installed:1b'},{'base_url':self.url,'api_key':'sk-synthetic-openai-key-123456'},{'base_url':'http://127.0.0.1:1'}):
   with self.subTest(changes=changes),self.assertRaises(ValueError):self.save(backend='ollama',**changes)
  with self.assertRaises(ValueError):self.save(backend='codex',api_provider='openai',base_url=self.url)
  self.assertEqual(settings.config(self.root)['backend'],'codex')
 def test_catalog_uses_a_draft_address_and_skips_embedding_models(self):
  self.assertEqual(catalog.available_models(self.root,provider='ollama',base_url=self.url)['models'],['hf.co/example/model:Q4_K_M','qwen3.5:4b'])
  self.assertFalse((self.root/'assistant_backend.json').exists())
  for changes in ({'provider':'ollama'},{'provider':'ollama','base_url':self.url,'key':'sk-synthetic-openai-key-123456'},{'provider':'openai','base_url':self.url,'key':'sk-synthetic-openai-key-123456'}):
   with self.subTest(changes=changes),self.assertRaises(ValueError):catalog.available_models(self.root,**changes)
 def test_server_outside_the_speaker_lan_is_rejected_before_connecting(self):
  (self.root/'linux_network.json').write_text(json.dumps(NETWORK))
  with patch.object(api,'client_options') as options,self.assertRaisesRegex(ValueError,'LAN'):self.save(backend='ollama',base_url='http://203.0.113.5:11434')
  options.assert_not_called()
  settings.require_ollama_lan(self.root,'http://192.168.50.10:11434')
 def test_account_usage_is_not_queried(self):
  from ai_account_usage import snapshot
  self.assertEqual(snapshot(self.root,'ollama')['status'],'unsupported')

class OllamaEgressTests(OllamaCase):
 def test_dashboard_host_name_is_allowed_only_inside_the_lan(self):
  answers={'tower':'192.168.50.10','other':'192.168.50.11'};calls=[]
  def resolver(host,port,*args,**kwargs):calls.append(host);return [(2,1,6,'',(answers[host],port or 0))]
  policy=EgressPolicy(lan=NETWORK['subnet'],api_host='localhost',resolver=resolver,local_hosts=lambda:settings.ollama_hosts(self.root))
  with self.assertRaises(PermissionError):policy.resolve('tower',11434)
  (self.root/'assistant_backend.json').write_text('{"backend":"ollama","ollama":{"base_url":"http://Tower:11434"}}')
  self.assertEqual(policy.resolve('tower',11434)[0][4][0],'192.168.50.10');policy.check_connect(('192.168.50.10',11434))
  with self.assertRaises(PermissionError):policy.resolve('other',11434)
  answers['tower']='203.0.113.5'
  with self.assertRaises(PermissionError):policy.resolve('tower',11434)
  self.assertEqual(calls,['tower','tower'])
 def test_speaker_processes_accept_the_backend(self):
  for name in ('device_agent_process.py','offline_bot.py'):
   source=(Path(api.__file__).parent/name).read_text(encoding='utf-8-sig');self.assertIn("'ollama':'localhost'",source);self.assertIn('ollama_hosts',source)

class OllamaVoiceTests(OllamaCase):
 def setUp(self):
  super().setUp();self.addCleanup(api.close)
  item=patch.object(api,'ROOT',self.root);item.start();self.addCleanup(item.stop)
 def test_voice_question_runs_a_tool_and_answers_through_the_local_server(self):
  import speech_pipeline
  (self.root/'assistant_backend.json').write_text(json.dumps({'backend':'ollama','ollama':{'base_url':self.url}}))
  session=NS(call_tool=AsyncMock(return_value=result()));connection={'url':'http://127.0.0.1:1/mcp','headers':{}}
  with patch.object(speech_pipeline,'ROOT',self.root),patch('mini_timers.handle',return_value=None),patch('ha_local_assist.handle',return_value=None),\
   patch.object(api,'prompt',return_value=('Synthetic instructions',[{'role':'user','content':'Q'}],{'reasoning_effort':'low'})),\
   patch.object(api,'optional_mcp_connection',return_value=connection),patch.object(api,'connect_mcp',AsyncMock(return_value=(session,[tool('ha_call_service',False)]))):
   self.assertEqual(speech_pipeline.answer('Tell me something'),'Done.')
  session.call_tool.assert_awaited_once();self.assertEqual([path for path,_ in self.server.requests],['/v1/responses','/v1/responses'])
  for _,body in self.server.requests:
   self.assertEqual(body['reasoning'],{'effort':'none'});self.assertEqual({item['type'] for item in body['tools']},{'function'})
   for field in ('include','store','parallel_tool_calls','previous_response_id'):self.assertNotIn(field,body)
  self.assertIn('reasoning',[item.get('type') for item in self.server.requests[1][1]['input']])
 def test_changed_address_replaces_the_running_client(self):
  path=self.root/'assistant_backend.json';path.write_text(json.dumps({'backend':'ollama','ollama':{'base_url':self.url}}))
  first=api.runtime(self.root);self.assertIs(api.runtime(self.root),first)
  path.write_text(json.dumps({'backend':'ollama','ollama':{'base_url':'http://127.0.0.1:1'}}));self.assertIsNot(api.runtime(self.root),first)

class OllamaRequestTests(unittest.IsolatedAsyncioTestCase):
 async def test_effort_mapping_and_no_web_search(self):
  for effort,expected in [('low','none'),('medium','low'),('high','high')]:
   client=NS(responses=NS(create=AsyncMock(return_value=response(text='Four.'))))
   await api.run_turn(client,None,[],{'backend':'ollama','model':'qwen3.5:4b','web_search':True},'',[],{'reasoning_effort':effort},stats())
   request=client.responses.create.call_args.kwargs;self.assertEqual(request['reasoning'],{'effort':expected});self.assertEqual(request['tools'],[])

class OllamaErrorTests(unittest.TestCase):
 def test_unreachable_server_and_missing_model_have_clear_messages(self):
  import httpx,openai
  error=openai.APIConnectionError(request=httpx.Request('POST','http://127.0.0.1:1/v1/responses'))
  self.assertEqual(errors.classify(error,'ollama')['error_code'],'api_unavailable');self.assertEqual(errors.classify(error,'openai')['error_code'],'api_error')
  self.assertIn('Ollama',errors.message(error,'ollama','en'))
  for language in errors.message_catalog():
   text=errors.message(errors.ResponseFailure('model_not_found'),'ollama',language);self.assertIn('Ollama',text)
  self.assertIn('not installed',errors.message(errors.ResponseFailure('model_not_found'),'ollama','en'))
  self.assertIn('for this key',errors.message(errors.ResponseFailure('model_not_found'),'openai','en'))

if __name__=='__main__':unittest.main()

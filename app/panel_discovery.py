"""Bounded mDNS discovery and read-only version metadata; no pairing or changes."""
import ipaddress,json,socket,threading,time
from pathlib import Path
from panel_data import ROOT,atomic_json,read_json
from speaker_transport_profiles import MODELS
_LOCK=threading.Lock()
_MODELS_LOCK=threading.Lock()
_LAST=0

def scan_models(root=ROOT):
    """Models included in a scan. Everything supported is on until switched off."""
    disabled=read_json(Path(root)/'speaker_scan.json',{}).get('disabled',[])
    return [{'model':model,'enabled':model not in disabled} for model in MODELS]

def set_scan_model(data,root=ROOT):
    if not isinstance(data,dict) or set(data)!={'model','enabled'} or data['model'] not in MODELS or type(data['enabled']) is not bool:raise ValueError('Nieprawidłowy wybór modelu głośnika.')
    with _MODELS_LOCK:
        disabled=[item['model'] for item in scan_models(root) if (not data['enabled'] if item['model']==data['model'] else not item['enabled'])]
        if len(disabled)==len(MODELS):raise ValueError('Pozostaw włączony co najmniej jeden model głośnika.')
        atomic_json(Path(root)/'speaker_scan.json',{'disabled':disabled})
        return scan_models(root)

def scan(root=ROOT,duration=4):
    global _LAST
    from network_environment import load
    network=load(root);subnet=ipaddress.ip_network(network['subnet'])
    if not _LOCK.acquire(blocking=False):raise ValueError('Skanowanie już trwa.')
    browser=zeroconf=None
    try:
        if time.monotonic()-_LAST<15 and _LAST:raise ValueError('Odczekaj 15 sekund przed kolejnym skanowaniem.')
        from zeroconf import Zeroconf,ServiceBrowser,ServiceListener,IPVersion
        found={};lock=threading.Lock()
        wanted={item['model'].casefold():item['model'] for item in scan_models(root) if item['enabled']}
        class Listener(ServiceListener):
            def add_service(self,zc,kind,name):self.update_service(zc,kind,name)
            def remove_service(self,zc,kind,name):pass
            def update_service(self,zc,kind,name):
                info=zc.get_service_info(kind,name,timeout=1000)
                if info is None:return
                props={k.decode('utf-8','replace'):v.decode('utf-8','replace') if isinstance(v,bytes) else str(v)
                    for k,v in info.properties.items()}
                model=wanted.get(props.get('md','').strip().casefold())
                if model is None:return
                ips=[str(ipaddress.IPv4Address(a)) for a in info.addresses if len(a)==4]
                ips=[ip for ip in ips if ipaddress.ip_address(ip) in subnet]
                if not ips:return
                item={'id':props.get('id',name)[:150],'name':props.get('fn',name)[:100],
                    'model':model,'ip':ips[0],'port':info.port,'discovered_at':time.time()}
                with lock:
                    if len(found)<64:found[item['id']]=item
        zeroconf=Zeroconf(interfaces=[network['local_ip']],ip_version=IPVersion.V4Only)
        browser=ServiceBrowser(zeroconf,'_googlecast._tcp.local.',Listener())
        time.sleep(max(1,min(6,duration)))
        with lock:items=list(found.values())
        from speaker_firmware import enrich
        enrich(items)
        _LAST=time.monotonic()
        atomic_json(Path(root)/'panel_devices.json',{'scanned_at':time.time(),'devices':items})
        return len(items)
    finally:
        if browser is not None:browser.cancel()
        if zeroconf is not None:zeroconf.close()
        _LOCK.release()

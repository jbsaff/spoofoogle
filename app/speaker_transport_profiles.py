"""Hardware-generation boundary; voice, intents, timers and AI stay shared."""
from dataclasses import dataclass

BOOTSTRAP_HOSTS=('clients3.google.com','android.clients.google.com','lycraservice-pa.googleapis.com','www.googleapis.com','homeplatformmesh-pa.googleapis.com','gcm-http.googleapis.com','play.googleapis.com','tools.google.com','www.gstatic.com')

@dataclass(frozen=True)
class TransportProfile:
    name:str
    model:str
    generation:int
    bootstrap_hosts:tuple=BOOTSTRAP_HOSTS
    alpn:tuple=('h2',)

GEN1=TransportProfile('google_home_mini_gen1','Google Home Mini',1)
GEN2=TransportProfile('google_nest_mini_gen2','Google Nest Mini',2)
# The full-size speaker shares the Mini transport; not yet confirmed on hardware.
HOME=TransportProfile('google_home','Google Home',1)
PROFILES=(GEN1,GEN2,HOME)
MODELS=tuple(profile.model for profile in PROFILES)

def for_model(model):
    for profile in PROFILES:
        if profile.model==model:return profile
    raise ValueError('Unsupported speaker model')

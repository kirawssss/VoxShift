"""Contrôles CPU sans chargement des modèles ni accès aux données personnelles."""
import ast
import hashlib
import os
import sys
import time
import threading
from pathlib import Path
from types import SimpleNamespace
os.environ["CUDA_VISIBLE_DEVICES"] = "-1"
import numpy as np
import torch
from scipy.signal import butter, sosfilt
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from infer.module import commons

torch.set_num_threads(1)
root=Path(__file__).resolve().parents[1]
src=(root/"training/train_voice.py").read_text("utf8")
tree=ast.parse(src)
for node in tree.body:
    if isinstance(node,ast.ClassDef) and node.name=="Trainer":
        node=next(m for m in node.body if getattr(m,"name","")=="run")
    if isinstance(node,ast.FunctionDef) and node.name in ("quiet_parts","load_clips","epoch_order","run"):
        exec(compile(ast.Module(body=[node],type_ignores=[]),"offline","exec"))
SR=40000
rng=np.random.default_rng(42)
stop_asked=threading.Event()
say=lambda *a,**kw:None

def check_cuts():
    for length in [40000,159999,160000,160001,239999,320000,320001,900000]:
        y=rng.normal(size=length).astype("f")
        parts=list(quiet_parts(y))
        assert all(SR <= len(x) <= 4*SR for x in parts)
        assert np.array_equal(np.concatenate(parts),y)
    y=np.ones(6*SR,"f")*.1
    y[3*SR+2000:3*SR+5000]=0
    assert 3*SR+2000 <= len(next(quiet_parts(y))) <= 3*SR+5000
    globals()["audio_files"]=lambda _: [Path("a"),Path("b"),Path("c")]
    globals()["librosa"]=SimpleNamespace(load=lambda path,**kw:(y if path!="c" else y*np.nan,SR),
        effects=SimpleNamespace(split=lambda x,**kw:[(0,len(x))]))
    assert len(load_clips(None))==2

def check_batches():
    for n in (8,9,13,16,63,196,400):
        items=[(range(int(i)),) for i in rng.integers(100,401,n)]
        for carry in range(8):
            assert sorted(epoch_order(items,8,rng,carry))==list(range(n))
    items=[(range(int(i)),) for i in rng.integers(100,401,196)]
    orig=[];new=[]
    for _ in range(20):
        orig.extend(rng.permutation(len(items)))
        new.extend(epoch_order(items,8,rng,len(new)%8))
    def frames(order):
        lens=np.array([len(items[i][0]) for i in order]).reshape(-1,8)
        return int((((lens.max(1)+49)//50)*50*8).sum())
    print("Trames calculées pour lots synthétiques",frames(orig),frames(new),
          round(100*(1-frames(new)/frames(orig)),1),"% économisées")
    assert frames(new)<frames(orig)

def check_mel():
    torch.manual_seed(0)
    mel=torch.rand(125,1025)
    for n in (100,250,400):
        spec=torch.rand(8,1025,n)
        ids=torch.linspace(0,n-32,8).long()
        project=lambda x:torch.log(torch.clamp(mel@x,min=1e-5))
        a=commons.slice_segments(project(spec),ids,32)
        b=project(commons.slice_segments(spec,ids,32))
        torch.testing.assert_close(a,b)

def check_retry():
    seen=[]
    def step(picked):
        if len(picked)>4:
            raise torch.cuda.OutOfMemoryError()
        seen.extend(picked)
        return torch.tensor(1.)
    opt=SimpleNamespace(zero_grad=lambda **kw:None)
    t=SimpleNamespace(step=0,batch=8,order=list(range(8)),avg=None,opt_g=opt,opt_d=opt,
                      new_scaler=lambda:None,train_step=step,rng=rng)
    run(t,list(range(8)),2)
    assert seen==list(range(8))

def check_step():
    """Un vrai pas d’optimisation CPU sur deux petits réseaux de substitution."""
    import torch.nn.functional as F
    ns=dict(torch=torch,F=F,commons=commons,SEGMENT=12800,HOP=400,N_FFT=2048)
    for node in tree.body:
        if getattr(node,"name",None) in {"Trainer","Spectral","make_batch","discriminate"}:
            exec(compile(ast.Module(body=[node],type_ignores=[]),"offline","exec"),ns)
    class SmallG(torch.nn.Module):
        def __init__(self):
            super().__init__()
            self.gain=torch.nn.Parameter(torch.tensor(.6))
        def forward(self,phone,lens,pitch,pitchf,spec,lens2,sid):
            ids=lens-32
            fake=phone[:,:32,0].repeat_interleave(400,dim=1)[:,None]*self.gain
            z=spec[:,:1]*self.gain
            zeros=torch.zeros_like(z)
            return fake, ids, None, torch.ones_like(z), (None,z,zeros,zeros,None,zeros)
    class Judge(torch.nn.Module):
        def __init__(self):
            super().__init__()
            self.conv=torch.nn.Conv1d(1,2,5,stride=4)
        def forward(self,x):
            features=self.conv(x)
            return features.mean(2), [features]
    t=ns["Trainer"].__new__(ns["Trainer"])
    t.cuda=False
    t.device=torch.device("cpu")
    t.spectral=ns["Spectral"].__new__(ns["Spectral"])
    t.spectral.window=torch.hann_window(2048)
    t.spectral.mel=torch.rand(125,1025)*.01
    t.net_g=SmallG()
    t.net_d=torch.nn.Module()
    t.net_d.discriminators=torch.nn.ModuleList([Judge(),Judge()])
    t.ready()
    original=t.net_g.gain.detach().clone()
    items=[(torch.randn(n,768),torch.ones(n,dtype=torch.long),torch.ones(n),torch.randn(n*400)) for n in (105,127)]
    for _ in range(2):
        assert torch.isfinite(t.train_step(items))
        assert all(p.grad is None for net in (t.net_g,t.net_d) for p in net.parameters())
    assert not torch.equal(original,t.net_g.gain)
    print("Deux étapes CPU OK")

if __name__=="__main__":
    check_cuts()
    check_batches()
    check_mel()
    check_retry()
    check_step()
    print("OK")

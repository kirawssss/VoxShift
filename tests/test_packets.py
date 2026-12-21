"""Simule les paquets WASAPI sans ouvrir de périphérique (Windows)."""
import ctypes as C
from pathlib import Path
import sys
from unittest.mock import patch
import numpy as np
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"app"))
import headset_aec as mod


def packets(dtype, flags):
    a=mod.HeadsetAEC(48000)
    samples=np.zeros((480,2),dtype)
    samples[:,0]=.5 if dtype==np.float32 else 2**(np.iinfo(dtype).bits-2)
    calls=[]

    def fake(cap, slot, *args, types):
        calls.append(slot)
        if slot==5:
            args[0]._obj.value=480 if len(calls)==1 else 0
        elif slot==3:
            args[0]._obj.value=samples.ctypes.data
            args[1]._obj.value=480
            args[2]._obj.value=flags
        return 0

    with patch.object(mod,"_call",fake):
        a._drain(None,48000,2,dtype)
    assert calls==[5,3,4,5]
    assert np.allclose(a.ref.take(480,48000),0 if flags&2 else .25)
    a.stop()


if __name__=="__main__":
    for dtype in (np.int16,np.int32,np.float32):
        for flag in (0,1,2):
            packets(dtype,flag)
    a=mod.HeadsetAEC(48000)
    with patch.object(mod,"default_client",side_effect=RuntimeError("test")):
        a.start()
        a.worker.join(2)
        assert a.error=="test"
        x=np.ones(480,"f")
        assert a.process(x) is x
        a.stop()
    print("WASAPI simulé OK")

"""Tests hors ligne, sans accès aux périphériques, à Discord ou aux modèles."""
import sys
import time
from pathlib import Path
from unittest.mock import patch
import numpy as np
from scipy.signal import butter, sosfilt, resample_poly
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'app'))
from echo_filter import Reference, EchoFilter


def main():
    rng = np.random.default_rng(108)
    results, costs, joint = [], [], []
    for sr in [44100, 48000]:
        sos = butter(3, [150, 4400], fs=sr, btype="bandpass", output="sos")

        def signal(n):
            return sosfilt(sos, rng.normal(size=n)).astype("f")*.18

        for ms in [40, 60, 100, 200]:
            n = sr*ms//1000
            for delay in [0, sr//25, sr//5]:
                f = EchoFilter(sr)
                ref = signal(n + sr//4)
                start = len(ref)-n-delay
                leak = (.13*ref[start:start+n] - .026*ref[start-7:start+n-7])
                y = leak + signal(n)*.002
                cleaned = f.clean(y,ref)
                db = 20*np.log10(np.linalg.norm(y)/max(np.linalg.norm(cleaned),1e-10))
                results.append(db)
                assert db > 12,(sr,ms,delay,db)
                local = signal(n)*.23
                mix = local + leak
                result = f.clean(mix,ref)
                joint.append(20*np.log10(np.linalg.norm(leak)/max(np.linalg.norm(result-local),1e-10)))
                assert np.linalg.norm(result-local) <= 1.01*np.linalg.norm(leak)
                assert np.array_equal(f.clean(local,ref),local)
                assert np.array_equal(f.clean(local,None),local)
                assert np.array_equal(f.clean(local,ref*0),local)
                assert np.array_equal(f.clean(local*0,ref),local*0)
                assert np.isfinite(f.clean(y,ref[:-sr//200])).all()
                if sr == 48000 and ms == 100:
                    r = Reference()
                    for packet in np.split(ref,35):
                        r.push(packet,sr)
                    for i in range(50):
                        for k in range(0,len(ref),480):
                            r.push(ref[k:k+480],sr,k==0)
                        t = time.perf_counter()
                        f.clean(y,r.take(n,sr))
                        costs.append(1000*(time.perf_counter()-t))
    print("Simultaneous signals, improved cases",sum(v > 3 for v in joint),"/",len(joint))
    print("Echo attenuation dB min/median",np.min(results),np.median(results))
    print("100 ms blocks, CPU ms median/p95",np.percentile(costs,[50,95]))
    r = Reference()
    r.push(np.ones(4800,"f"),48000)
    assert len(r.take(4410,44100)) == 4410
    with patch('echo_filter.time.monotonic',return_value=r.stamp+.1):
        assert r.take(4800,48000) is None
    r.push(np.zeros(480,'f'),48000,True)
    assert not r.take(4800,48000).any()
    print("OK")


if __name__ == "__main__":
    main()

"""0.9.3: iRacing dingsta (nulūžo, užmuštas), o mūsų rankena jo atmintį dar laiko gyvą: „connected“ lieka, kadras
nebesikeičia. Overlay'ai turi dingti, o gija nesisukti tuščiai. Tikra Windows bendroji atmintis."""
import ctypes
import mmap
import struct
import sys
import time

import pytest

from lth_timing import irsdk

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="tik Windows")
# kol lth_timing/irsdk.py neturi STALE_S pataisos, klaida čia atkartojama; su pataisa testai privalomi
needs_fix = pytest.mark.xfail(not hasattr(irsdk, "STALE_S"), reason="irsdk.STALE_S dar nėra", strict=True)


class FakeSim:
    """Viena telemetrijos reikšmė (SessionTime) tame pačiame išdėstyme kaip iRacing."""

    def __init__(self, signaled=False):
        k = self.k = ctypes.WinDLL("kernel32")
        k.CreateEventW.restype = ctypes.c_void_p
        # rankinis įvykis: signaled=True - liko „yra naujų duomenų“, WaitForSingleObject grįžta iškart
        self.ev = ctypes.c_void_p(k.CreateEventW(None, True, signaled, irsdk.EVENT_NAME))
        self.mm = mmap.mmap(-1, irsdk.MEMMAP_SIZE, irsdk.MEMMAP_NAME)
        irsdk._HEADER.pack_into(self.mm, 0, 2, 1, 60, 0, 0, 1000, 1, 2000, 1, 16, 0, 0)
        irsdk._VARHDR.pack_into(self.mm, 2000, 5, 0, 1, False, b"SessionTime", b"", b"s")
        self.tick = 0
        self.frame()

    def frame(self):
        self.tick += 1
        struct.pack_into("<d", self.mm, 4096, self.tick / 60)
        irsdk._VARBUF.pack_into(self.mm, irsdk._HEADER.size, self.tick, 4096, 0, 0)

    def close(self):
        self.mm.close()
        self.k.CloseHandle(self.ev)


@pytest.fixture
def sim(request):
    s = FakeSim(getattr(request, "param", False))
    yield s
    s.close()


def test_frames_arrive(sim):
    src = irsdk.LiveSource()
    got = []
    for _ in range(5):
        sim.frame()
        f = src.wait_frame(20)
        got.append(f.SessionTime)
    assert got == [pytest.approx(i / 60) for i in range(2, 7)]
    src.close()


@needs_fix
@pytest.mark.parametrize("sim", [True], indirect=True)
def test_dead_sim_does_not_spin(sim):
    src = irsdk.LiveSource()
    n, cpu, t0 = 0, time.thread_time(), time.perf_counter()
    while time.perf_counter() - t0 < 1.0:
        src.wait_frame(200, 0.0)
        n += 1
    cpu = time.thread_time() - cpu
    src.close()
    assert n < 400 and cpu < 0.5, (n, cpu)


@needs_fix
def test_dead_sim_disconnects(sim, monkeypatch):
    monkeypatch.setattr(irsdk, "STALE_S", 1.0, raising=False)
    src = irsdk.LiveSource()
    assert src.wait_frame(20) is not None and src.connected
    end = time.monotonic() + 4
    while src.connected and time.monotonic() < end:
        src.wait_frame(50)
    assert not src.connected
    assert src.wait_frame(50) is None  # tas pats senas kadras iš naujo prisijungus - vis dar ne duomenys
    sim.frame()  # atsigavo (ilgas trasos krovimas)
    assert src.wait_frame(50) is not None
    src.close()

from concurrent.futures import ThreadPoolExecutor
from time import monotonic,sleep
from threading import Event
from uuid import UUID
import pytest
from reviewer_access import Denied
from review_exchange import ReviewExchange

SESSION = UUID(int=1)
REVIEWER = UUID(int=2)
OPERATOR = UUID(int=3)
HASHES = ("a"*64,"b"*64)

def arrive(x,phase,arm):
    until=monotonic()+1
    while monotonic()<until:
        try: return x.read_original(SESSION,phase,arm,REVIEWER)
        except Denied: sleep(.002)
    raise RuntimeError("trusted producer did not offer evidence")

def test_continuous_session_requires_one_arm_at_a_time_then_ordered_ack():
    x=ReviewExchange(SESSION,REVIEWER,5)
    with ThreadPoolExecutor() as pool:
        for phase in ("pre","post"):
            with pytest.raises(Denied): x.acknowledge(SESSION,phase,REVIEWER,HASHES)
            for arm,digest in zip(("off","on"),HASHES):
                job=pool.submit(x.offer_screened_and_wait,session=SESSION,phase=phase,arm=arm,
                                raw_digest=digest,payload=(phase+arm).encode())
                packet=arrive(x,phase,arm)
                assert not job.done()
                for subject in (OPERATOR,UUID(int=5)):
                    with pytest.raises(Denied): x.inspect(SESSION,phase,arm,subject,packet.bundle_digest)
                with pytest.raises(Denied): x.inspect(SESSION,phase,arm,REVIEWER,"0"*64)
                x.inspect(SESSION,phase,arm,REVIEWER,packet.bundle_digest)
                assert job.result(1)==packet and x.was_inspected(phase,arm,packet.bundle_digest)
                with pytest.raises(Denied): x.inspect(SESSION,phase,arm,REVIEWER,packet.bundle_digest)
            with pytest.raises(Denied): x.acknowledge(SESSION,phase,REVIEWER,HASHES[::-1])
            with pytest.raises(Denied): x.acknowledge(SESSION,phase,OPERATOR,HASHES)
            assert x.acknowledge(SESSION,phase,REVIEWER,HASHES)
            x.await_verified(phase,HASHES)
            with pytest.raises(Denied): x.acknowledge(SESSION,phase,REVIEWER,HASHES)
    x.close()
    with pytest.raises(Denied): x.read_original(SESSION,"post","on",REVIEWER)

def test_no_viewer_means_no_advance():
    waiting=Event()
    scoped=ReviewExchange(SESSION,REVIEWER,3)
    wait=scoped._cv.wait
    def signal(remaining):
        waiting.set()
        return wait(remaining)
    scoped._cv.wait=signal
    with pytest.raises(Denied):
        scoped.read_original(SESSION,"pre","off",OPERATOR,wait_s=1)
    with pytest.raises(Denied):
        scoped.read_original(SESSION,"pre","on",REVIEWER,wait_s=1)
    assert not waiting.is_set()
    with ThreadPoolExecutor() as pool:
        pending=pool.submit(scoped.read_original,SESSION,"pre","off",REVIEWER,wait_s=2)
        try:
            assert waiting.wait(.6)
            producer=pool.submit(scoped.offer_screened_and_wait,session=SESSION,phase="pre",arm="off",
                                 raw_digest=HASHES[0],payload=b"published later")
            packet=pending.result(1)
            assert packet.payload==b"published later"
            scoped.inspect(SESSION,"pre","off",REVIEWER,packet.bundle_digest)
            assert producer.result(1)==packet
        finally:
            scoped.close()
    x=ReviewExchange(SESSION,REVIEWER,.02)
    with pytest.raises(Denied):
        x.offer_screened_and_wait(session=SESSION,phase="pre",arm="off",raw_digest=HASHES[0],payload=b"fixture")
    with pytest.raises(Denied):
        x.acknowledge(SESSION,"pre",REVIEWER,HASHES)

def test_wrong_order_and_close_cancel_scope():
    x=ReviewExchange(SESSION,REVIEWER,1)
    with pytest.raises(Denied):
        x.offer_screened_and_wait(session=SESSION,phase="post",arm="on",raw_digest=HASHES[0],payload=b"fixture")
    with pytest.raises(Denied): x.phase()

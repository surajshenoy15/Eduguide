import json
import time
import threading
from .config import get_settings
from .security import otp_digest

settings = get_settings()
_mem = {}
_lock = threading.Lock()

def _redis():
    if settings.demo and settings.redis_url == 'memory://':
        return None
    try:
        import redis
        client = redis.Redis.from_url(settings.redis_url, socket_connect_timeout=1)
        client.ping()
        return client
    except Exception:
        if settings.demo:
            return None
        raise RuntimeError('Redis is required for OTP and rate limiting in production')

def request_code(email: str, otp: str):
    key = 'otp:'+email.lower()
    r = _redis()
    if r:
        if not r.set('otp_cooldown:'+email.lower(), '1', ex=60, nx=True):
            return False
        r.setex(key, 300, json.dumps({'digest':otp_digest(email,otp),'attempts':0}))
        return True
    with _lock:
        old = _mem.get(key)
        if old and old['cooldown'] > time.time():
            return False
        _mem[key] = {'digest':otp_digest(email,otp), 'attempts':0, 'expires':time.time()+300,'cooldown':time.time()+60}
        return True

def validate_code(email: str, code: str) -> bool:
    import hmac
    key = 'otp:'+email.lower()
    r = _redis()
    if r:
        from redis.exceptions import WatchError
        for _ in range(4):
            try:
                with r.pipeline() as p:
                    p.watch(key)
                    raw = p.get(key)
                    if not raw: return False
                    rec = json.loads(raw)
                    if rec['attempts'] >= 5: return False
                    ok = hmac.compare_digest(rec['digest'], otp_digest(email,code))
                    p.multi()
                    if ok: p.delete(key)
                    else:
                        rec['attempts'] += 1
                        p.set(key, json.dumps(rec), keepttl=True)
                    p.execute()
                    return ok
            except WatchError:
                continue
        return False
    with _lock:
        rec = _mem.get(key)
        if not rec or rec['expires'] < time.time() or rec['attempts'] >= 5: return False
        ok = hmac.compare_digest(rec['digest'],otp_digest(email,code))
        if ok: _mem.pop(key,None)
        else: rec['attempts']+=1
        return ok

def throttle(key: str, limit: int, seconds: int):
    r = _redis()
    if r:
        n = r.incr('rl:'+key)
        if n == 1: r.expire('rl:'+key, seconds)
        return n <= limit
    with _lock:
        k = 'rate:'+key
        rec = _mem.get(k)
        if not rec or rec['expires'] < time.time():
            _mem[k]={'count':1,'expires':time.time()+seconds}
            return True
        rec['count']+=1
        return rec['count'] <= limit

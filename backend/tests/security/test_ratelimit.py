from app.security.ratelimit import RateLimiter


def test_hit_allows_up_to_limit_then_blocks():
    now = [1000.0]
    rl = RateLimiter(time_fn=lambda: now[0])
    assert [rl.hit("k", 3, 60) for _ in range(5)] == [True, True, True, False, False]
    assert rl.hit("other", 3, 60) is True


def test_sliding_window_expires_old_hits():
    now = [1000.0]
    rl = RateLimiter(time_fn=lambda: now[0])
    for _ in range(3):
        rl.hit("k", 3, 60)
    assert rl.hit("k", 3, 60) is False
    now[0] += 61
    assert rl.hit("k", 3, 60) is True


def test_blocked_does_not_record_and_reset_clears():
    now = [0.0]
    rl = RateLimiter(time_fn=lambda: now[0])
    assert rl.blocked("k", 2, 60) is False
    rl.hit("k", 2, 60)
    rl.hit("k", 2, 60)
    assert rl.blocked("k", 2, 60) is True
    rl.reset("k")
    assert rl.blocked("k", 2, 60) is False

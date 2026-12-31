from arq import create_pool
from arq.connections import RedisSettings

from tests.conftest import LIVE_REDIS_URL


async def test_job_goes_through_redis_to_running_worker():
    """Needs the worker container: nothing in this process runs the job."""
    pool = await create_pool(RedisSettings.from_dsn(LIVE_REDIS_URL))
    try:
        job = await pool.enqueue_job("ping")
        assert await job.result(timeout=10) == "pong"
    finally:
        await pool.aclose()

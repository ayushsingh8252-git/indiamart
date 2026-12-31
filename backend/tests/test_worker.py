from arq import create_pool
from arq.connections import RedisSettings

from app.config import get_settings


async def test_job_goes_through_redis_to_running_worker():
    """Needs the worker container: nothing in this process runs the job."""
    pool = await create_pool(RedisSettings.from_dsn(get_settings().redis_url))
    try:
        job = await pool.enqueue_job("ping")
        assert await job.result(timeout=10) == "pong"
    finally:
        await pool.aclose()

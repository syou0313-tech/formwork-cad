from src.core.logger import setup_logging, get_logger
from src.monitoring import PerformanceMonitor, monitor_execution_time
import time
import asyncio

# Setup logging
setup_logging(log_format="json")
logger = get_logger("test_logger")

@monitor_execution_time(task_name="sample_task")
def sample_task():
    logger.info("Executing sample task...")
    time.sleep(0.1)
    return "Done"

@monitor_execution_time(task_name="async_sample_task")
async def async_sample_task():
    logger.info("Executing async sample task...")
    await asyncio.sleep(0.1)
    return "Async Done"

async def main():
    logger.info("Starting logging check...")
    
    # 1. Normal log
    logger.info("This is an INFO log", extra={"user_id": 123, "action": "test"})
    
    # 2. Performance Monitor (Context Manager)
    with PerformanceMonitor(operation_name="heavy_calculation", extra_tags={"complexity": "high"}):
        logger.debug("Inside context manager")
        time.sleep(0.2)
        
    # 3. Decorator (Sync)
    sample_task()
    
    # 4. Decorator (Async)
    await async_sample_task()
    
    # 5. Error log
    try:
        with PerformanceMonitor(operation_name="error_operation"):
            raise ValueError("Test Error")
    except ValueError:
        logger.exception("Caught expected exception")

    logger.info("Logging check finished.")

if __name__ == "__main__":
    asyncio.run(main())

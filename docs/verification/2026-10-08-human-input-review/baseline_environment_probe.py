import asyncio, importlib.util
spec = importlib.util.spec_from_file_location("baseline_probe", "/repo/backend/tests/test_baseline_snapshot.py")
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
asyncio.run(module._load_current_quantities(recalc=False))
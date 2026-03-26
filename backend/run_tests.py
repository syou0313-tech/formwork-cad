
import sys
import pytest

if __name__ == "__main__":
    print("Running tests from inside python script...")
    sys.path.append(".")
    exit_code = pytest.main(["tests/test_calculation.py", "-v", "--tb=long", "--junitxml=result.xml"])
    print(f"Pytest Finished with code: {exit_code}")

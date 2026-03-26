
import subprocess
import sys

def run_tests():
    print("Running tests with filtered output...")
    # pytestを実行し、出力をキャプチャ
    args = [sys.executable, "-m", "pytest", "tests/test_spatial_calculation.py", "--tb=short"]
    result = subprocess.run(
        args,
        capture_output=True,
        text=True,
        env={"PYTHONPATH": ".", "DATABASE_URL": "postgresql://postgres:postgres@db:5432/formwork_test"}
    )
    
    print(f"Exit Code: {result.returncode}")
    print("--- STDERR (Errors) ---")
    print(result.stderr)
    
    print("--- STDOUT (Failures) ---")
    lines = result.stdout.splitlines()
    for line in lines:
        if "FAILED" in line or "Error" in line or "E   " in line:
            print(line)
            
    # 全体サマリーも表示
    print("--- SUMMARY ---")
    print(lines[-1] if lines else "No output")

if __name__ == "__main__":
    run_tests()

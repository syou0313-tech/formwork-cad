import sys
from pathlib import Path

def read_log():
    log_path = Path('frontend/e2e/e2e_progress.log')
    if not log_path.exists():
        print("Log file not found.")
        return

    try:
        # Read all simply (file shouldn't be too huge)
        content = log_path.read_text(encoding='utf-8', errors='replace')
        lines = content.splitlines()
        print("--- Log Tail (Last 200 lines) ---")
        for line in lines[-200:]:
            print(line)
    except Exception as e:
        print(f"Error reading log: {e}")

if __name__ == "__main__":
    read_log()

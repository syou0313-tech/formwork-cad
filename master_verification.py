import subprocess
import sys
import os
import shutil
from datetime import datetime
import time

# Configuration
LOG_DIR = "verification_logs"
BACKEND_CONTAINER = "formwork-backend"
DB_CONTAINER = "formwork-db"

# Colors
GREEN = "\033[92m"
RED = "\033[91m"
RESET = "\033[0m"
BOLD = "\033[1m"
CYAN = "\033[96m"

def log(msg, color=RESET):
    timestamp = datetime.now().strftime("%H:%M:%S")
    print(f"[{timestamp}] {color}{msg}{RESET}")

def setup_logs():
    if os.path.exists(LOG_DIR):
        try:
            shutil.rmtree(LOG_DIR)
        except:
            pass
    if not os.path.exists(LOG_DIR):
        os.makedirs(LOG_DIR)
    log(f"Created log directory: {LOG_DIR}", GREEN)

def run_command(command, log_file, check_fn=None, timeout=None):
    log_path = os.path.join(LOG_DIR, log_file)
    log(f"Running: {command}", BOLD)
    
    start_time = time.time()
    
    with open(log_path, "w", encoding="utf-8") as f:
        try:
            process = subprocess.Popen(
                command, 
                shell=True, 
                stdout=subprocess.PIPE, 
                stderr=subprocess.STDOUT,
                text=True,
                encoding='utf-8',
                errors='replace'
            )
            
            full_output = ""
            for line in process.stdout:
                f.write(line)
                f.flush()
                full_output += line
                # Optional: Show progress dots or lines
                # print(".", end="", flush=True) 

            process.wait(timeout=timeout)
            
            if process.returncode != 0:
                log(f"\n❌ Command failed with exit code {process.returncode}. See {log_path}", RED)
                return False

            if check_fn:
                if not check_fn(full_output):
                    log(f"\n❌ Output verification failed! See {log_path}", RED)
                    return False
            
            log(f" ✅ Success ({int(time.time() - start_time)}s)", GREEN)
            return True

        except subprocess.TimeoutExpired:
            process.kill()
            log(f"\n❌ Command timed out after {timeout}s", RED)
            return False
        except Exception as e:
            log(f"\n❌ Exception: {e}", RED)
            return False

# --- Verifiers ---

def verify_seed(output):
    return "Project '新栄1丁目' created" in output or "Project registered" in output or "Success" in output

def verify_e2e(output):
    return "passed" in output

def verify_audit(output):
    return "Audit Passed" in output

# --- Main ---

def main():
    log("=== Master Verification: Production Readiness (Simulated AI) ===", BOLD + CYAN)
    setup_logs()
    
    # Phase 0: Reset
    log("\n--- Phase 0: System Reset ---", BOLD)
    # We assume docker-compose restart was already done manually or is stable.
    # But to be sure, let's reset DB schema if needed? 
    # For now, let's trust the 'init_db_schema' inside the seed script or run it explicitly.
    log("Running schema initialization...", CYAN)
    if not run_command(f'docker exec {BACKEND_CONTAINER} python scripts/init_db_schema.py', "phase0_init.log"):
        sys.exit(1)

    # Phase 1: Data Seeding (Simulating AI)
    log("\n--- Phase 1: AI Simulation (Data Seeding) ---", BOLD)
    log("Running register_analyzed_project.py to seed 'ideal' data...", CYAN)
    # Note: Ensure the script actually runs.
    cmd_seed = f'docker exec {BACKEND_CONTAINER} python scripts/register_analyzed_project.py'
    if not run_command(cmd_seed, "phase1_seed.log"): 
        sys.exit(1)

    # Phase 1.5: Generate Geometries (Critical Missing Step)
    log("\n--- Phase 1.5: Geometry Generation ---", BOLD)
    log("Generating 3D Soloids for all members...", CYAN)
    cmd_geo = f'docker exec {BACKEND_CONTAINER} python scripts/run_spatial_calc.py'
    if not run_command(cmd_geo, "phase1_geo.log"):
        sys.exit(1)

    # Phase 4: E2E Test (Phase 2 in new plan)
    log("\n--- Phase 2: Integrated Operation (E2E) ---", BOLD)
    log("Executing UI Calculation workflow via Playwright...", CYAN)
    # This test selects the seeded project and clicks "Calculate"
    cmd_e2e = 'cd frontend && npx playwright test e2e/scenarios.spec.ts --reporter=line'
    if not run_command(cmd_e2e, "phase2_e2e.log", verify_e2e):
        sys.exit(1)
        
    # Phase 3: Post-Calculation Audit
    log("\n--- Phase 3: Post-Calculation Audit ---", BOLD)
    log("Auditing database for calculation integrity...", CYAN)
    cmd_audit = f'docker exec {BACKEND_CONTAINER} python scripts/verify_project_data.py'
    if not run_command(cmd_audit, "phase3_audit.log", verify_audit):
        sys.exit(1)

    log("\n✨ ALL SYSTEMS GO: The software is verified for production use.", GREEN + BOLD)

if __name__ == "__main__":
    main()

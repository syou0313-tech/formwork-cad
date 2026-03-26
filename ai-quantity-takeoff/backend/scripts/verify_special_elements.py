
import asyncio
import sys
import os
import json

# Add backend directory to sys.path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.services.member_detection_service import MemberDetectionService, MemberType

async def verify_special_elements():
    print("[TEST] Special Elements Verification (Stairs & Elevator)")
    print("=" * 60)
    
    # Initialize service in mock mode (use_ai=False) to verify data structure
    # Note: Logic for Prompt generation is in the class, so we can verify prompt too if needed.
    service = MemberDetectionService(use_ai=False)
    
    # Path to a dummy image (doesn't matter for mock)
    # We use an existing file to avoid file not found error if check exists
    dummy_path = "c:/Users/syou/formwork_estimation_system/ai-quantity-takeoff/backend/uploads/blueprint_structure_page0.png"
    
    if not os.path.exists(dummy_path):
        print(f"[WARN] Dummy file not found at {dummy_path}, creating a placeholder.")
        # Create a dummy file if needed, but for now let's hope it exists or mock doesn't check
        pass

    # Detect members (Mock)
    print("RUNNING: detect_members_with_ai (Mock Mode)")
    result = await service.detect_members_with_ai(dummy_path, "1F")
    
    # Check results
    print(f"\n[FILE] Result for 1F:")
    stairs_found = False
    ev_found = False
    
    for member in result.members:
        print(f"  - {member.symbol} ({member.member_type}): {member.grid_position}")
        
        if member.symbol == "Stairs" and member.member_type == MemberType.SLAB:
            stairs_found = True
        
        if member.symbol == "EV Shaft" and member.member_type == MemberType.WALL:
            ev_found = True
            
    print("-" * 30)
    
    if stairs_found:
        print("[OK] Stairs detected successfully (as Slab)")
    else:
        print("[NG] Stairs NOT detected")
        
    if ev_found:
        print("[OK] Elevator detected successfully (as Wall)")
    else:
        print("[NG] Elevator NOT detected")
        
    # Verify Prompt Content (Logic Check)
    print("\n[CHECK] Prompt Logic Check:")
    prompt = service._create_detection_prompt("1F")
    if "階段" in prompt and "エレベーター" in prompt:
        print("[OK] Prompt contains instructions for Stairs and Elevator")
    else:
        print("[NG] Prompt missing instructions")

if __name__ == "__main__":
    asyncio.run(verify_special_elements())

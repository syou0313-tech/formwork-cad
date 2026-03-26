
import asyncio
from src.services.hybrid_analysis_service import hybrid_analysis_service
from unittest.mock import MagicMock

# Mock Gemini to avoid API costs/latency for this logic test
# We want to verify that project_knowledge is correctly formatted into the prompt string.

async def test_context_injection():
    print("Testing Context Injection...")
    
    # Mocking _analyze_semantic_intent to inspect arguments (if we were unit testing)
    # But since we want to see if the PROMPT is built correctly, we might need to inspect the method internals or trust the logs.
    
    # Let's actually run the real method but with a mock Gemini model using a spy.
    
    mock_model = MagicMock()
    mock_response = MagicMock()
    mock_response.text = '{"target_layer": "WALL", "scale_ratio": 100, "attributes": {"fc": "FC30"}}'
    mock_model.generate_content.return_value = mock_response
    
    # Temporarily replace model
    original_model = hybrid_analysis_service.model
    hybrid_analysis_service.model = mock_model
    
    knowledge = {
        "concrete_strength": ["FC30"],
        "finishes": [{"area": "Ext", "type": "Tile"}]
    }
    
    try:
        # Call the method
        # Note: We need to pass valid instruction and empty images list
        result = hybrid_analysis_service._analyze_semantic_intent(
            instruction="Identify walls",
            images=["MockImage"],
            context="",
            project_knowledge=knowledge
        )
        
        print("Result:", result)
        
        # Verify the call arguments to model.generate_content
        call_args = mock_model.generate_content.call_args
        if call_args:
            inputs = call_args[0][0]
            system_prompt = inputs[0]
            
            if "Concrete Strength (FC): FC30" in system_prompt:
                print("SUCCESS: Context 'FC30' found in System Prompt.")
            else:
                print("FAILURE: Context 'FC30' NOT found in System Prompt.")
                print(f"Prompt dump: {system_prompt[:200]}...")
                
            if "Finishes: 1 items" in system_prompt:
                 print("SUCCESS: Context 'Finishes' found in System Prompt.")
            else:
                 print("FAILURE: Context 'Finishes' NOT found.")

        else:
            print("FAILURE: Model was not called.")

    finally:
        # Restore model
        hybrid_analysis_service.model = original_model

if __name__ == "__main__":
    loop = asyncio.new_event_loop()
    loop.run_until_complete(test_context_injection())

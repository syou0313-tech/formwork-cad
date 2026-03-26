
import unittest
from unittest.mock import MagicMock, patch
from src.services.hybrid_analysis_service import HybridAnalysisService

class TestAdvancedPrompt(unittest.TestCase):
    def setUp(self):
        self.service = HybridAnalysisService()
        self.service.model = MagicMock()
        
    def test_prompt_structure(self):
        # Mock Gemini Response with rigorous formatting
        mock_response_json = """
        ```json
        {
          "reasoning": "1. Scale bar indicates 1:200. 2. Legend shows red solid lines as Shear Walls. 3. Instruction asks for length.",
          "target_layer": "SHEAR_WALL",
          "scale_ratio": 200.0,
          "operation": "calculate_length"
        }
        ```
        """
        self.service.model.generate_content.return_value.text = mock_response_json
        
        # Execute
        result = self.service._analyze_semantic_intent(
            context="high_rise_building.pdf", 
            instruction="Calculate shear walls", 
            images=["fake_image"]
        )
        
        # Verify CoT and Output
        self.assertIn("reasoning", result)
        self.assertEqual(result["scale_ratio"], 200.0)
        self.assertEqual(result["operation"], "calculate_length")
        
        # Verify Config (Low Temp)
        args, kwargs = self.service.model.generate_content.call_args
        config = kwargs.get('generation_config')
        self.assertEqual(config.temperature, 0.2, "Temperature should be low for precision")
        
        print(f"✅ Advanced Prompt CoT: {result['reasoning']}")

if __name__ == '__main__':
    unittest.main()

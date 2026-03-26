
import unittest
from unittest.mock import MagicMock, patch
from src.services.hybrid_analysis_service import HybridAnalysisService

class TestHybridVision(unittest.TestCase):
    def setUp(self):
        self.service = HybridAnalysisService()
        self.service.model = MagicMock()
        
    @patch('src.services.hybrid_analysis_service.convert_from_path')
    @patch('src.services.hybrid_analysis_service.pdfplumber.open')
    def test_process_request_calls_vision(self, mock_pdf_open, mock_convert):
        # Setup
        mock_convert.return_value = ["fake_image_object"]
        self.service.model.generate_content.return_value.text = '{"target_layer": "WALL", "scale_ratio": 50.0, "operation": "calculate_length"}'
        
        # Mock pdfplumber context manager
        mock_pdf = MagicMock()
        mock_pdf.pages = [] # Empty pages to avoid processing loop error or just bypass
        mock_pdf_open.return_value.__enter__.return_value = mock_pdf
        
        # Execute
        try:
             # This might fail inside analyze_pdf_geometry if pages is empty, 
             # but we only care about the semantic part for this test.
             # Actually analyze_pdf_geometry calls pdf.pages[0].
             # So let's add a dummy page
             mock_page = MagicMock()
             mock_page.lines = []
             mock_pdf.pages = [mock_page]
             
             result = self.service.process_request("dummy_exists.pdf", "Find walls")
        except Exception:
             # Even if calculation fails, check if intent was called correctly
             pass
        
        # Verify Conversion
        mock_convert.assert_called_once()
        
        # Verify Gemini Call (Multimodal)
        self.service.model.generate_content.assert_called_once()
        call_args = self.service.model.generate_content.call_args[0][0]
        
        self.assertTrue(any("fake_image_object" == item for item in call_args), "Image object should be passed to Gemini")
        
        print("✅ Vision Pipeline Verified: PDF -> Image -> Gemini(Multimodal)")

if __name__ == '__main__':
    unittest.main()


import pdfplumber
from typing import List, Dict, Any, Optional

class VectorService:
    """
    Deterministic Vector Analysis Service using pdfplumber.
    Extracts precise geometric data (lines, rects, text) from PDF.
    """

    def extract_vectors(self, pdf_path: str, page_number: int = 1) -> Dict[str, Any]:
        """
        Extract vector graphics and text from a specific PDF page.
        
        Args:
            pdf_path: Path to the PDF file.
            page_number: Page number to analyze (1-based index).
            
        Returns:
            Dict containing 'lines', 'rects', 'curves', 'text_objects', and 'page_info'.
        """
        results = {
            "page_info": {},
            "lines": [],
            "rects": [],
            "texts": []
        }

        try:
            with pdfplumber.open(pdf_path) as pdf:
                if page_number < 1 or page_number > len(pdf.pages):
                     raise ValueError(f"Page {page_number} is out of range. Total pages: {len(pdf.pages)}")

                page = pdf.pages[page_number - 1]
                
                # Page Info
                results["page_info"] = {
                    "width": page.width,
                    "height": page.height,
                    "page_number": page_number
                }

                # Extract Lines
                # pdfplumber lines are dictionaries with x0, y0, x1, y1 points.
                # Note: 'top' and 'bottom' are relative to Top-Left in pdfplumber's bbox usually, 
                # but raw line objects might use PDF coordinate system (bottom-up) or pre-normalized.
                # pdfplumber .lines returns objects with 'x0', 'top', 'x1', 'bottom' (normalized).
                for line in page.lines:
                    results["lines"].append({
                        "x1": line.get("x0"),
                        "y1": line.get("top"),
                        "x2": line.get("x1"),
                        "y2": line.get("bottom"),
                        "width": line.get("linewidth", 1),
                        "stroke": line.get("non_stroking_color") or line.get("stroking_color")
                    })

                # Extract Rectangles
                for rect in page.rects:
                    results["rects"].append({
                        "x": rect.get("x0"),
                        "y": rect.get("top"),
                        "width": rect.get("width"),
                        "height": rect.get("height"),
                        "fill": rect.get("non_stroking_color"),
                        "stroke": rect.get("stroking_color")
                    })

                # Extract Text with Layout
                # .extract_words() gives bounding boxes for words.
                for word in page.extract_words():
                    results["texts"].append({
                        "text": word.get("text"),
                        "x": word.get("x0"),
                        "y": word.get("top"),
                        "width": word.get("x1") - word.get("x0"),
                        "height": word.get("bottom") - word.get("top")
                    })

        except Exception as e:
            print(f"Vector extraction failed: {e}")
            raise e

        return results

    def filter_by_layer(self, vectors: Dict[str, Any], layer_keyword: str) -> Dict[str, Any]:
        """
        Filter vectors by layer (if available in future ezdxf implementation)
        or by some property.
        
        Currently pdfplumber doesn't robustly support layers (OCG).
        This is a placeholder for the logic:
        'AI says "Walls are red lines"', so we filter lines where 'stroke' is red.
        """
        pass

# Singleton
vector_service = VectorService()

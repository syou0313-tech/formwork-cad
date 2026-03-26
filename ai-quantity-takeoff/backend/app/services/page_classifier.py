"""
Semantic Page Classification Service

This module provides functionality to classify PDF pages into different types
(DRAWING, SPECIFICATION, TABLE, TEXT) to prevent the "green line problem"
where specification tables are misidentified as architectural walls.

Strategy:
1. Text Density Analysis (TvR: Text-to-Vector Ratio)
2. Negative Keyword Search
3. OCR-driven Context Understanding
"""

import pytesseract
from pdf2image import convert_from_path
from PIL import Image
from typing import Literal, Tuple

PageType = Literal["DRAWING", "SPECIFICATION", "TABLE", "TEXT", "UNKNOWN"]

# Negative keywords that indicate non-drawing pages
NEGATIVE_KEYWORDS = [
    # Japanese
    "特記仕様書", "仕上表", "凡例", "目次", "仕様",
    "工事概要", "適用基準", "使用材料", "施工方法",
    # English
    "General Notes", "Table of Contents", "Schedule",
    "Specifications", "Legend", "Notes", "Index"
]

# Formwork specification keywords (型枠仕様のキーワード)
FORMWORK_SPEC_KEYWORDS = [
    "型枠", "合板", "化粧", "打放し", "打ち放し",
    "転用", "仕上げ", "仕上",
    "formwork", "plywood", "finish"
]

# Minimum text density threshold (characters per 1000 pixels)
TEXT_DENSITY_THRESHOLD = 5.0

# Minimum confidence for OCR results
MIN_OCR_CONFIDENCE = 30


def extract_text_from_image(image: Image.Image, lang: str = "jpn+eng") -> Tuple[str, float]:
    """
    Extract text from an image using Tesseract OCR.
    
    Args:
        image: PIL Image object
        lang: Language codes (default: Japanese + English)
    
    Returns:
        Tuple of (extracted_text, average_confidence)
    """
    import os
    
    # モックモードの場合、OCRをスキップ
    use_mock = os.getenv("USE_MOCK_AI", "false").lower() == "true"
    if use_mock:
        return "dummy architectural drawing text", 80.0
    
    try:
        # Get detailed OCR data
        ocr_data = pytesseract.image_to_data(
            image, 
            lang=lang, 
            output_type=pytesseract.Output.DICT
        )
        
        # Extract text and calculate average confidence
        texts = []
        confidences = []
        
        for i, conf in enumerate(ocr_data['conf']):
            if conf > MIN_OCR_CONFIDENCE:
                text = ocr_data['text'][i].strip()
                if text:
                    texts.append(text)
                    confidences.append(conf)
        
        extracted_text = " ".join(texts)
        avg_confidence = sum(confidences) / len(confidences) if confidences else 0
        
        return extracted_text, avg_confidence
    
    except Exception as e:
        print(f"OCR Error: {e}")
        return "", 0.0


def calculate_text_density(image: Image.Image, text: str) -> float:
    """
    Calculate text density (characters per 1000 pixels).
    
    Args:
        image: PIL Image object
        text: Extracted text
    
    Returns:
        Text density value
    """
    total_pixels = image.width * image.height
    char_count = len(text.replace(" ", ""))
    
    # Normalize to per 1000 pixels
    density = (char_count / total_pixels) * 1000
    return density


def contains_negative_keywords(text: str) -> bool:
    """
    Check if text contains any negative keywords.
    
    Args:
        text: Text to check
    
    Returns:
        True if negative keywords are found
    """
    text_lower = text.lower()
    
    for keyword in NEGATIVE_KEYWORDS:
        if keyword.lower() in text_lower:
            return True
    
    return False


def classify_page_type(image_path: str) -> Tuple[PageType, dict]:
    """
    Classify a page into DRAWING, SPECIFICATION, TABLE, TEXT, or UNKNOWN.
    
    Args:
        image_path: Path to the image file (or PDF page converted to image)
    
    Returns:
        Tuple of (page_type, metadata)
    """
    try:
        # Load image
        if image_path.lower().endswith('.pdf'):
            # Convert PDF page to image
            images = convert_from_path(image_path, first_page=1, last_page=1)
            image = images[0] if images else None
        else:
            image = Image.open(image_path)
        
        if image is None:
            return "UNKNOWN", {"error": "Failed to load image"}
        
        # Extract text using OCR
        extracted_text, ocr_confidence = extract_text_from_image(image)
        
        # Calculate text density
        text_density = calculate_text_density(image, extracted_text)
        
        # Check for negative keywords
        has_negative_keywords = contains_negative_keywords(extracted_text)
        
        # Classification logic
        metadata = {
            "text_length": len(extracted_text),
            "text_density": round(text_density, 2),
            "ocr_confidence": round(ocr_confidence, 2),
            "has_negative_keywords": has_negative_keywords,
            "sample_text": extracted_text[:200] if extracted_text else ""
        }
        
        # Decision tree
        if has_negative_keywords:
            if "仕様" in extracted_text or "Specification" in extracted_text:
                return "SPECIFICATION", metadata
            elif "表" in extracted_text or "Table" in extracted_text or "Schedule" in extracted_text:
                return "TABLE", metadata
            else:
                return "TEXT", metadata
        
        # High text density indicates non-drawing page
        if text_density > TEXT_DENSITY_THRESHOLD:
            return "TEXT", metadata
        
        # Low text density with low confidence = likely a drawing
        if text_density < TEXT_DENSITY_THRESHOLD and ocr_confidence < 50:
            return "DRAWING", metadata
        
        # Default: uncertain
        return "UNKNOWN", metadata
    
    except Exception as e:
        return "UNKNOWN", {"error": str(e)}


def is_formwork_specification(text: str) -> bool:
    """
    Check if the page contains formwork specifications.
    
    Args:
        text: Extracted text from the page
    
    Returns:
        True if formwork specification keywords are found
    """
    text_lower = text.lower()
    
    for keyword in FORMWORK_SPEC_KEYWORDS:
        if keyword.lower() in text_lower:
            return True
    
    return False


def should_skip_page(page_type: PageType) -> bool:
    """
    Determine if a page should be skipped from vector analysis.
    
    Args:
        page_type: Classified page type
    
    Returns:
        True if page should be skipped
    """
    return page_type in ["SPECIFICATION", "TABLE", "TEXT"]

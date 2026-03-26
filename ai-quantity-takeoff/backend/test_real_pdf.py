#!/usr/bin/env python3
"""
Test script to analyze real PDF blueprints using Gemini AI.
This will test the full AI analysis pipeline.
"""
import sys
import json
sys.path.insert(0, '/app')

from app.services.llm_engine import analyze_image_with_gemini
from app.services.geo_calc import calculate_quantities
from PIL import Image
import fitz  # PyMuPDF

def convert_pdf_to_image(pdf_path: str, page_num: int = 0) -> str:
    """Convert first page of PDF to image for AI analysis."""
    doc = fitz.open(pdf_path)
    page = doc[page_num]
    
    # Render at high resolution
    mat = fitz.Matrix(2.0, 2.0)  # 2x zoom for better quality
    pix = page.get_pixmap(matrix=mat)
    
    # Save as temporary image
    img_path = pdf_path.replace('.pdf', f'_page{page_num}.png')
    pix.save(img_path)
    doc.close()
    
    print(f"✅ Converted PDF page {page_num} to image: {img_path}")
    return img_path

def test_blueprint_analysis(pdf_path: str, blueprint_name: str):
    """Test AI analysis on a real blueprint."""
    print("=" * 70)
    print(f"Testing: {blueprint_name}")
    print("=" * 70)
    
    try:
        # Step 1: Convert PDF to image
        print("\n[Step 1] Converting PDF to image...")
        img_path = convert_pdf_to_image(pdf_path, page_num=0)
        
        # Step 2: AI Analysis
        print("\n[Step 2] Running Gemini AI analysis...")
        print("(This may take 10-30 seconds...)")
        ai_result = analyze_image_with_gemini(img_path)
        
        print(f"\n✅ AI Analysis Complete!")
        print(f"   - Scale detected: {ai_result.scale_info.raw_text}")
        print(f"   - Pixels per meter: {ai_result.scale_info.pixels_per_meter}")
        print(f"   - Rooms detected: {len(ai_result.rooms)}")
        
        # Step 3: Geometric Calculation
        print("\n[Step 3] Calculating quantities...")
        quantities = calculate_quantities(ai_result)
        
        print(f"\n✅ Calculation Complete!")
        print(f"\n{'Room Name':<20} {'Area (m²)':<12} {'Perimeter (m)':<15} {'Wall Area (m²)'}")
        print("-" * 70)
        for q in quantities:
            print(f"{q['name']:<20} {q['area_m2']:<12.2f} {q['perimeter_m']:<15.2f} {q['wall_area_m2']:.2f}")
        
        # Save results
        result_path = pdf_path.replace('.pdf', '_result.json')
        with open(result_path, 'w', encoding='utf-8') as f:
            json.dump({
                'blueprint': blueprint_name,
                'ai_analysis': ai_result.dict(),
                'quantities': quantities
            }, f, ensure_ascii=False, indent=2)
        
        print(f"\n✅ Results saved to: {result_path}")
        return True
        
    except Exception as e:
        print(f"\n❌ Error during analysis: {e}")
        import traceback
        traceback.print_exc()
        return False

if __name__ == "__main__":
    print("\n" + "=" * 70)
    print("AI QUANTITY TAKEOFF - REAL BLUEPRINT TEST")
    print("=" * 70)
    
    # Test with design blueprint (意匠図)
    success1 = test_blueprint_analysis(
        "/app/uploads/blueprint_design.pdf",
        "新栄1丁目 意匠図"
    )
    
    print("\n\n")
    
    # Test with structure blueprint (構造図)
    success2 = test_blueprint_analysis(
        "/app/uploads/blueprint_structure.pdf",
        "新栄1丁目 構造図"
    )
    
    print("\n" + "=" * 70)
    if success1 and success2:
        print("✅ ALL TESTS PASSED")
        sys.exit(0)
    else:
        print("❌ SOME TESTS FAILED")
        sys.exit(1)

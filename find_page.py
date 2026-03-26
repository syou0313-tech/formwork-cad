
import fitz
import sys
import os

# Windows encoding fix
sys.stdout.reconfigure(encoding='utf-8')

def find_structural_plan(pdf_path):
    if not os.path.exists(pdf_path):
        print("PDF not found.")
        return

    doc = fitz.open(pdf_path)
    print(f"Analyzing {len(doc)} pages...")
    
    candidates = []

    # Keywords for "2F Structural Plan"
    # To distinguish PLAN from LIST/NOTES, check for member symbols frequency
    
    primary_keywords = ["2F", "2階", "２階"]
    type_keywords = ["伏図", "見上", "床伏", "梁伏"]
    member_keywords = ["G1", "G2", "C1", "C2", "B1", "B2"] # Symbols likely to appear MANY times in a plan

    for i, page in enumerate(doc):
        text = page.get_text()
        score = 0
        hits = []
        
        # Check Floor (Must have)
        if any(k in text for k in primary_keywords):
            score += 10
            hits.append("FLOOR_MATCH")
        
        # Check Type (Must have)
        if any(k in text for k in type_keywords):
            score += 10
            hits.append("TYPE_MATCH")
            
        # Count members (Density check)
        member_count = 0
        for mk in member_keywords:
            member_count += text.count(mk)
        
        if member_count > 0:
            hits.append(f"MEMBERS:{member_count}")
            # High member density = Plan View
            score += member_count
        
        if score > 0:
            candidates.append({
                "page": i + 1,
                "score": score,
                "hits": hits,
                "snippet": text[:50].encode('ascii', 'ignore').decode('ascii') # Safe preview
            })

    candidates.sort(key=lambda x: x["score"], reverse=True)

    print("\n=== ANALYSIS RESULT ===")
    if candidates:
        print(f"MOST_LIKELY_PAGE: {candidates[0]['page']}")
        print(f"CONFIDENCE_SCORE: {candidates[0]['score']}")
        print(f"DETAILS: {candidates[0]['hits']}")
        
        print("\nTop 3 Candidates:")
        for c in candidates[:3]:
            # Print cleanly
            print(f"Page {c['page']}: Score {c['score']} Hits={c['hits']}")
    else:
        print("NO_MATCH_FOUND")


if __name__ == "__main__":
    pdf_path = r"backend/uploads/新栄1丁目　構造図.pdf"
    find_structural_plan(pdf_path)

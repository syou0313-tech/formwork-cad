import google.generativeai as genai
import pdf2image
import shutil

print("Checking google-generativeai...")
try:
    print(f"genai version: {genai.__version__}")
except Exception as e:
    print(f"Failed to import google.generativeai: {e}")

print("Checking pdf2image...")
try:
    print(f"pdf2image version: {pdf2image.__version__}")
except Exception as e:
    print(f"Failed to import pdf2image: {e}")

print("Checking poppler-utils...")
if shutil.which("pdftoppm"):
    print("poppler-utils (pdftoppm) found.")
else:
    print("poppler-utils (pdftoppm) NOT found.")
    exit(1)

print("AI Environment Check Passed!")


import google.generativeai as genai
import inspect

print(f"GenAI Version: {genai.__version__}")

try:
    model = genai.GenerativeModel('gemini-pro')
    print("Methods available in GenerativeModel:")
    methods = [m for m in dir(model) if not m.startswith('_')]
    print(methods)
except Exception as e:
    print(f"Failed to inspect model: {e}")

try:
    # Check old way if new way fails
    print("\nTop level genai methods:")
    print([m for m in dir(genai) if not m.startswith('_')])
except:
    pass

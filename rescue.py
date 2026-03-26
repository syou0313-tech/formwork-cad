
import os
import codecs

FILES = [
    "frontend/js/components.js"
]

def rescue():
    for fpath in FILES:
        if not os.path.exists(fpath):
            print(f"File not found: {fpath}")
            continue
            
        print(f"Checking {fpath}...")
        with open(fpath, 'rb') as f:
            raw = f.read()
        
        # 1. Try UTF-16
        try:
            decoded = raw.decode('utf-16')
            print(f"SUCCESS: Decoded {fpath} with UTF-16.")
            with open(fpath, 'w', encoding='utf-8') as f_out:
                f_out.write(decoded)
            print("Restored to UTF-8.")
            continue
        except:
            pass
            
        # 2. Try CP932
        try:
            decoded = raw.decode('cp932')
            print(f"SUCCESS: Decoded {fpath} with CP932.")
            with open(fpath, 'w', encoding='utf-8') as f_out:
                f_out.write(decoded)
            print("Restored to UTF-8.")
            continue
        except:
            pass

        # 3. Force UTF-8 Replace
        print("Forcing UTF-8 with replace...")
        decoded = raw.decode('utf-8', errors='replace')
        with open(fpath, 'w', encoding='utf-8') as f_out:
            f_out.write(decoded)
        print("Done (Lossy).")

if __name__ == "__main__":
    rescue()

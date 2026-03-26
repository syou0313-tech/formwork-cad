import sys
import os

def read_tail(filepath, n_lines=200):
    try:
        if not os.path.exists(filepath):
            print(f"File not found: {filepath}")
            return

        with open(filepath, 'rb') as f:
            f.seek(0, 2)
            filesize = f.tell()
            seek_pos = max(0, filesize - 65536) # Read last 64KB
            f.seek(seek_pos)
            data = f.read()
            
            text = data.decode('utf-8', errors='replace')
            print(text)
            
    except Exception as e:
        print(f"Error: {e}")

if __name__ == "__main__":
    if len(sys.argv) > 1:
        read_tail(sys.argv[1])
    else:
        print("Usage: python read_tail_log.py <filepath>")

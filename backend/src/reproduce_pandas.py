import pandas as pd
from uuid import uuid4
from io import StringIO, BytesIO

print("Start")
try:
    data = [{"id": uuid4(), "name": "Test"}]
    df = pd.DataFrame(data)
    print("DataFrame created")
    print(df)

    # CSV
    s = StringIO()
    df.to_csv(s, index=False)
    print("CSV exported")
    
    # Excel
    print("Testing Excel...")
    b = BytesIO()
    with pd.ExcelWriter(b, engine='openpyxl') as writer:
        df.to_excel(writer, index=False)
    print("Excel exported")
except Exception as e:
    print(f"Error: {e}")
    import traceback
    traceback.print_exc()

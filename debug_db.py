from sqlalchemy import create_engine, text

# Connect to DB
engine = create_engine("sqlite:///formwork_estimation.db")

with engine.connect() as conn:
    result = conn.execute(text("SELECT * FROM projects"))
    rows = result.fetchall()
    
    print(f"Total Projects: {len(rows)}")
    for row in rows:
        print(f"Project: {row.id} - {row.title}")

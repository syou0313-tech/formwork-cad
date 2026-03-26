import requests
import webbrowser
import os

def test_quotation_html():
    url = "http://127.0.0.1:8000/api/export/quotation"
    payload = {
        "project_title": "見積書テスト案件",
        "items": [
            {
                "name": "型枠組み立て",
                "category": "labor",
                "quantity": 150.0,
                "unit": "m2",
                "unit_price": 5500.0,
                "amount": 825000.0,
                "remarks": "3階壁"
            },
            {
                "name": "コンパネ",
                "category": "material",
                "quantity": 50.0,
                "unit": "枚",
                "unit_price": 2000.0,
                "amount": 100000.0,
                "remarks": "12mm厚"
            }
        ]
    }
    
    try:
        print(f"POST {url}")
        response = requests.post(url, json=payload)
        
        if response.status_code == 200:
            print("Success! Got HTML.")
            html_file = "test_quotation.html"
            with open(html_file, "w", encoding="utf-8") as f:
                f.write(response.text)
            print(f"Saved to {html_file}")
            # webbrowser.open('file://' + os.path.realpath(html_file))
        else:
            print(f"Failed. Status: {response.status_code}")
            print(response.text)

    except Exception as e:
        print(f"Error: {e}")

if __name__ == "__main__":
    test_quotation_html()

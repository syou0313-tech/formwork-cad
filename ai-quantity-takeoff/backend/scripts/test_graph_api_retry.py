
import asyncio
import httpx
from uuid import UUID
import sys
import os
import time

# パス追加
sys.path.append(os.path.join(os.path.dirname(__file__), '..'))

# バックエンドURL
BASE_URL = "http://127.0.0.1:8000"

async def main():
    async with httpx.AsyncClient(timeout=30.0) as client:
        # DB起動待ちを含めてリトライ
        for i in range(5):
            try:
                print(f"Attempt {i+1}: Fetching projects...")
                resp = await client.get(f"{BASE_URL}/api/projects/")
                if resp.status_code == 200:
                    break
            except Exception as e:
                print(f"Connection failed: {e}")
            
            print("Waiting for server/DB...")
            await asyncio.sleep(2)
        else:
            print("Failed to connect after multiple attempts.")
            return

        projects = resp.json()
        if not projects:
            print("No projects found. Please create a project first.")
            return
        
        project_id = projects[0]['id']
        print(f"Testing with Project ID: {project_id}")

        # 2. グラフ取得テスト
        print(f"\nTesting GET /api/projects/{project_id}/graph ...")
        try:
            resp = await client.get(f"{BASE_URL}/api/projects/{project_id}/graph")
            if resp.status_code == 200:
                graph_data = resp.json()
                nodes = graph_data.get('nodes', [])
                edges = graph_data.get('edges', [])
                print(f"SUCCESS: Retrieved {len(nodes)} nodes and {len(edges)} edges.")
                
                # ノードがあれば移動テストへ
                if nodes:
                    target_node = nodes[0]
                    node_id = target_node['id']
                    print(f"\nProceeding to test move_node with Node ID: {node_id}")
                    
                    # 3. ノード移動テスト
                    new_x = target_node['x'] + 100.0
                    new_y = target_node['y'] + 50.0
                    new_z = target_node['z']
                    
                    payload = {"x": new_x, "y": new_y, "z": new_z}
                    
                    move_resp = await client.post(f"{BASE_URL}/api/nodes/{node_id}/move", json=payload)
                    if move_resp.status_code == 200:
                        moved_node = move_resp.json()
                        print(f"SUCCESS: Node moved. New coords: ({moved_node['x']}, {moved_node['y']}, {moved_node['z']})")
                    else:
                        print(f"FAILED to move node. Status: {move_resp.status_code}, Detail: {move_resp.text}")

            else:
                print(f"FAILED. Status: {resp.status_code}, Detail: {resp.text}")
                
        except Exception as e:
            print(f"Error during graph API test: {e}")

if __name__ == "__main__":
    asyncio.run(main())

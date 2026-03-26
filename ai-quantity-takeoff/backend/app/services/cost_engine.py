from typing import List, Dict, Any, Optional
from uuid import UUID
from app.db.database import get_db_session

class CostEngine:
    def __init__(self):
        # No persistent client needed - use context manager for each operation
        # Cache for session (naive implementation for MVP)
        self.items_map = {}
        self.price_map = {}
        self.composition_map = {} # item_id -> list of child relations

    def enrich_quantities(self, quantities: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """
        Enrich geometric quantities with cost data from Daika (DB).
        Now supports RECURSIVE ASSEMBLY (Phase 9).
        """
        if not quantities:
            return []

        enriched_data = []
        
        # 1. Load Data (Batch Fetch)
        self._load_master_data()

        # 2. Enrich Data
        for q in quantities:
            category = q.get('category', 'other')
            
            # Feature: Mapping Logic (Strategy Pattern candidate)
            # Map "Human Category" -> "Technical Assembly Code"
            target_code = self._map_category_to_code(category)
            
            # Find root item
            cost_item = self.items_map.get(target_code)
            
            cost_info = {
                'item_code': target_code,
                'item_name': cost_item['name'] if cost_item else f"Unmapped ({category})",
                'unit': cost_item['unit'] if cost_item else 'm2',
                'unit_price': 0.0,
                'total_cost': 0.0,
                'breakdown': []
            }

            if cost_item:
                # Resolve Cost Recursively (Assembly Logic)
                # Resolve Cost Recursively (Assembly Logic)
                # Primary Quantity Logic:
                # If code implies Wall (A-WALL...), use 'wall_area_m2'. Else default 'area_m2'.
                if target_code.startswith('A-WALL') and 'wall_area_m2' in q:
                    quantity_val = q['wall_area_m2']
                    q['quantity_source'] = 'wall_area' # Debug info
                else:
                    quantity_val = q.get('area_m2', 0.0)
                    q['quantity_source'] = 'floor_area'
                
                # Recursively calculate unit price and breakdown
                resolved = self._resolve_assembly(cost_item['id'], 1.0) # 1.0 = Unit Price Calc
                
                cost_info['unit_price'] = resolved['total_cost']
                cost_info['breakdown'] = resolved['breakdown']
                cost_info['total_cost'] = int(quantity_val * cost_info['unit_price'])
            else:
                # Fallback for unmapped
                 cost_info['unit_price'] = self._get_fallback_price(category)
                 cost_info['total_cost'] = int(q.get('area_m2', 0.0) * cost_info['unit_price'])

            # Append enrichment info
            q_enriched = q.copy()
            q_enriched['cost_info'] = cost_info
            enriched_data.append(q_enriched)
            
        return enriched_data

    def _load_master_data(self):
        """Fetch all necessary master data into memory."""
        try:
            with get_db_session() as cursor:
                # Fetch Items
                cursor.execute("SELECT id, code, name, unit, category FROM cost_items")
                items_data = cursor.fetchall()
                self.items_map = {item['code']: dict(item) for item in items_data}
                # Also map by ID for recursion
                self.items_by_id = {item['id']: dict(item) for item in items_data}

                # Fetch Prices
                cursor.execute("SELECT item_id, price FROM cost_prices ORDER BY valid_from DESC")
                prices_data = cursor.fetchall()
                # Latest price logic
                self.price_map = {}
                for row in prices_data:
                    if row['item_id'] not in self.price_map:
                        self.price_map[row['item_id']] = row['price']
                
                # Fetch Compositions
                cursor.execute("SELECT * FROM daika_compositions")
                comp_data = cursor.fetchall()
                self.composition_map = {}
                for row in comp_data:
                    pid = row['parent_item_id']
                    if pid not in self.composition_map:
                        self.composition_map[pid] = []
                    self.composition_map[pid].append(dict(row))

        except Exception as e:
            print(f"WARN: DB fetch failed ({e}). Using MOCK data for robustness.")
            self._use_mock_data()

    def _resolve_assembly(self, item_id: str, multiplier: float, visited: set = None) -> Dict[str, Any]:
        """
        Recursive function to calculate cost of an item or assembly.
        Returns: { 'total_cost': float, 'breakdown': List }
        """
        if visited is None:
            visited = set()
            
        # Cycle Detection
        if item_id in visited:
            print(f"WARN: Cycle detected for item_id {item_id}. Stopping recursion.")
            return {
                'total_cost': 0.0,
                'breakdown': [{
                    'name': 'CYCLE_ERROR',
                    'quantity': 0,
                    'unit_price': 0,
                    'cost': 0,
                    'type': 'error'
                }]
            }
        
        visited.add(item_id)

        # Base Case: It's a leaf node if it has no children in composition_map
        children = self.composition_map.get(item_id, [])
        item = self.items_by_id.get(item_id)
        item_name = item['name'] if item else "Unknown"
        
        if not children:
            # Leaf: Get direct price
            unit_price = self.price_map.get(item_id, 0.0)
            total = unit_price * multiplier
            visited.remove(item_id) # Backtrack
            return {
                'total_cost': total,
                'breakdown': [{
                    'name': item_name,
                    'unit': item['unit'] if item else 'unknown',
                    'quantity': multiplier,
                    'unit_price': unit_price,
                    'cost': total,
                    'type': 'leaf'
                }]
            }
        
        # Composite: Sum children
        total_assembly_cost = 0.0
        breakdown_list = []
        
        for child_rel in children:
            child_id = child_rel['child_item_id']
            # Parse quantity/formula
            rel_qty = float(child_rel['quantity'])
            
            # Recursive Call
            child_multiplier = multiplier * rel_qty
            
            # Pass copy of visited or manual backtrack? Manual backtrack is more efficient.
            child_result = self._resolve_assembly(child_id, child_multiplier, visited)
            
            total_assembly_cost += child_result['total_cost']
            breakdown_list.extend(child_result['breakdown'])

        visited.remove(item_id) # Backtrack
        return {
            'total_cost': total_assembly_cost,
            'breakdown': breakdown_list # Flattened list for now
        }

    def _map_category_to_code(self, category: str) -> str:
        # Mapping Rule (MVP)
        if category == 'living': return 'A-WALL-STD' # Standard Wall Assembly
        if category == 'wet_area': return 'A-WALL-WET' # Waterproof Wall
        return 'M-GEN-001'

    def _get_fallback_price(self, category: str) -> float:
        if category == 'living': return 25000.0
        if category == 'wet_area': return 4500.0
        return 3000.0

    def _use_mock_data(self):
        """Populate maps with robust mock data for testing/demo."""
        # 1. Items
        living_id = "11111111-1111-1111-1111-111111111111"
        board_id = "22222222-2222-2222-2222-222222222222"
        lgs_id = "33333333-3333-3333-3333-333333333333"
        
        self.items_map = {
            'A-WALL-STD': {'id': living_id, 'code': 'A-WALL-STD', 'name': 'Standard Wall (Assembly)', 'unit': 'm2'},
            'M-BOARD-12': {'id': board_id, 'code': 'M-BOARD-12', 'name': 'Gypsum Board 12.5mm', 'unit': 'm2'},
            'M-LGS-65': {'id': lgs_id, 'code': 'M-LGS-65', 'name': 'LGS Stud 65', 'unit': 'm2'} # Simplified unit
        }
        self.items_by_id = {v['id']: v for k, v in self.items_map.items()}
        
        # 2. Prices (Leaf only)
        self.price_map = {
            board_id: 800.0,  # ¥800/m2
            lgs_id: 1200.0    # ¥1200/m2
        }
        
        # 3. Composition (Living Wall = 2x Board + 1x LGS)
        self.composition_map = {
            living_id: [
                {'child_item_id': board_id, 'quantity': 2.0}, # Double layer
                {'child_item_id': lgs_id, 'quantity': 1.0}
            ]
        }

# Singleton
cost_engine = CostEngine()

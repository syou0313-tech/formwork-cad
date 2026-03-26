import os
from supabase import create_client, Client, ClientOptions

# Initialize Supabase client
supabase_url = os.getenv("SUPABASE_URL")
# Use SERVICE_ROLE_KEY to bypass RLS for development
supabase_key = os.getenv("SUPABASE_SERVICE_ROLE_KEY") or os.getenv("SUPABASE_KEY")

if not supabase_url:
    print("Warning: SUPABASE_URL not set.")
if not supabase_key:
    print("Warning: SUPABASE_KEY not set.")

# Create a global client instance (with service role = bypasses RLS)
try:
    supabase: Client = create_client(supabase_url or "", supabase_key or "")
    print(f"✓ Supabase client initialized (using {'SERVICE_ROLE' if os.getenv('SUPABASE_SERVICE_ROLE_KEY') else 'ANON'} key)")
except Exception as e:
    print(f"Error initializing Supabase client: {e}")
    supabase = None

def get_supabase() -> Client:
    """Returns the global unauthenticated (or service-role) client."""
    if supabase is None:
        raise Exception("Supabase client not initialized. Check .env")
    return supabase

def get_authenticated_client(access_token: str) -> Client:
    """
    Returns a Supabase client authenticated with the user's JWT.
    This enables Row Level Security (RLS) policies to work correctly.
    """
    if not supabase_url or not supabase_key:
        raise Exception("Supabase credentials missing.")
        
    # Initialize a new client with the user's token headers
    # Note: We use the same URL/Key, but override headers for this request
    # Since supabase-py caches clients, we might need a clean way.
    # The standard way is to set the session or headers on a new instance.
    
    # Efficient approach: Use the global client structure but with custom headers
    # BUT supabase-py is stateful. Safer to create a lightweight instance or use 'options'
    
    # options = {
    #     "headers": {
    #         "Authorization": f"Bearer {access_token}",
    #         "apikey": supabase_key
    #     }
    # }
    
    
    if not supabase_key:
        print("❌ Supabase Key is missing in get_authenticated_client!")
    
    # Use ClientOptions object as required by newer supabase-py versions
    # Remove manual 'apikey' header; create_client handles it.
    options = ClientOptions(
        headers={
            "Authorization": f"Bearer {access_token}",
        }
    )
    
    # Create a fresh client instance for this request context
    client = create_client(supabase_url, supabase_key, options=options)
    return client

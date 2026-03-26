import { createBrowserClient } from '@supabase/ssr'

// Auth client - uses ANON key for normal authentication
export function createClient() {
    return createBrowserClient(
        process.env.NEXT_PUBLIC_SUPABASE_URL!,
        process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY!
    )
}

// Storage client - uses SERVICE_ROLE key to bypass RLS
export function createStorageClient() {
    const serviceKey = "sb_secret_rvcfj72fBsjuCwlOgKud7w_TpvZ1Gzk";

    return createBrowserClient(
        process.env.NEXT_PUBLIC_SUPABASE_URL!,
        serviceKey
    )
}

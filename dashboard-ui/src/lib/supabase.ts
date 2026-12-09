import { createBrowserClient } from "@supabase/ssr";

const supabaseUrl = process.env.NEXT_PUBLIC_SUPABASE_URL ?? "";
const supabaseAnonKey = process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY ?? "";

export function createClient() {
    return createBrowserClient(supabaseUrl, supabaseAnonKey);
}

// Lazily-created singleton. Call getSupabaseClient() in client components and interceptors.
// Never call at module load time — Next.js SSR/prerender runs before env vars are available.
let _client: ReturnType<typeof createClient> | null = null;

export function getSupabaseClient() {
    if (!_client) _client = createClient();
    return _client;
}

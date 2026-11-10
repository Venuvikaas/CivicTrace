import { handleAuth } from "../../../lib/auth/browser";
export const dynamic = "force-dynamic";
export const runtime = "nodejs";
export const GET = (request: Request) => handleAuth(request, "callback");

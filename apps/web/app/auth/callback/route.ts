import { handleAuth } from "../../../lib/auth/browser";
import { withPublicOrigin } from "../../../lib/public-request";
export const dynamic = "force-dynamic";
export const runtime = "nodejs";
export const GET = (request: Request) => withPublicOrigin(request, canonical => handleAuth(canonical, "callback"));

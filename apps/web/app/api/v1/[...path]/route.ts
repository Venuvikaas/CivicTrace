import { forwardApiRequest } from "../../../../lib/server-api-proxy";

import { withPublicOrigin } from "../../../../lib/public-request";

export const dynamic = "force-dynamic";
export const runtime = "nodejs";
const proxy = (request: Request) => withPublicOrigin(request, forwardApiRequest);
export const GET = proxy;
export const HEAD = proxy;
export const POST = proxy;
export const PUT = proxy;
export const PATCH = proxy;
export const DELETE = proxy;
export const OPTIONS = proxy;

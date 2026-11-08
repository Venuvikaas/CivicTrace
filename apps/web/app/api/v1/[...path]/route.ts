import { forwardApiRequest } from "../../../../lib/server-api-proxy";

export const dynamic = "force-dynamic";
export const runtime = "nodejs";
export const GET = forwardApiRequest;
export const HEAD = forwardApiRequest;
export const POST = forwardApiRequest;
export const PUT = forwardApiRequest;
export const PATCH = forwardApiRequest;
export const DELETE = forwardApiRequest;
export const OPTIONS = forwardApiRequest;

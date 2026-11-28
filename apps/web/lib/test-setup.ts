import { cleanup } from "@testing-library/react";
import { afterEach } from "vitest";

// Explicit registration is independent of implicit RTL module import order.
afterEach(cleanup);

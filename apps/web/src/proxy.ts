import { NextResponse, type NextRequest } from "next/server";

// Optimistic check only: no session cookie -> go to /login. The real check is
// the backend validating the session on every request (see lib/server-api.ts).
export function proxy(request: NextRequest) {
  if (!request.cookies.has("pp_session")) {
    const url = request.nextUrl.clone();
    url.pathname = "/login";
    url.search = "";
    return NextResponse.redirect(url);
  }
  return NextResponse.next();
}

export const config = {
  // Everything except the login page, the API proxy and static assets.
  // Exact segments only: "/login-x" or "/apix" are still checked.
  matcher: ["/((?!login$|login/|api/|_next/static/|_next/image/|favicon.ico$).*)"],
};

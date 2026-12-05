import { LoginForm } from "@/components/login-form";

export const metadata = { title: "Sign in" };

export default function LoginPage() {
  return (
    <main className="flex min-h-screen items-center justify-center px-4">
      <div className="w-full max-w-sm rounded-lg border border-border bg-surface p-6 shadow-sm">
        <h1 className="text-lg font-semibold">Poly Packaging ERP</h1>
        <p className="mb-5 mt-1 text-sm text-muted">Sign in with your work email.</p>
        <LoginForm />
        <p className="mt-5 text-xs text-muted">
          Prototype environment. Demo accounts are development-only (see README).
        </p>
      </div>
    </main>
  );
}

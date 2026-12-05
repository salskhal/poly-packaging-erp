import { Package2 } from "lucide-react";
import { LoginForm } from "@/components/login-form";
import { Card } from "@/components/ui/card";

export const metadata = { title: "Sign in" };

export default function LoginPage() {
  return (
    <main className="flex min-h-svh items-center justify-center bg-background px-4">
      <Card className="w-full max-w-sm p-6 shadow-md">
        <div className="mb-5 flex items-center gap-3">
          <span className="flex size-10 items-center justify-center rounded-xl bg-brand text-white shadow-xs">
            <Package2 className="size-5" />
          </span>
          <div>
            <h1 className="text-lg font-semibold tracking-tight text-foreground">
              Poly Packaging ERP
            </h1>
            <p className="text-xs text-muted-foreground">Sign in with your work email</p>
          </div>
        </div>
        <LoginForm />
        <p className="mt-5 border-t border-border pt-3 text-xs text-muted-foreground">
          Prototype environment. Demo accounts are development-only (see README).
        </p>
      </Card>
    </main>
  );
}

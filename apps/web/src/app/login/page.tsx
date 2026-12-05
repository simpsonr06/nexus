"use client";

import { GitBranch } from "lucide-react";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { nexusApi, NexusApiError } from "@/lib/api/client";
import { setStoredSession } from "@/lib/auth/session";

export default function LoginPage() {
  const router = useRouter();
  const [mode, setMode] = useState<"login" | "register">("login");
  const [email, setEmail] = useState("");
  const [fullName, setFullName] = useState("");
  const [password, setPassword] = useState("");
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [pending, setPending] = useState(false);

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setErrorMsg(null);
    setPending(true);
    try {
      if (mode === "register") {
        await nexusApi.register({
          email: email.trim(),
          full_name: fullName.trim(),
          password,
        });
      }
      const tokens = await nexusApi.login({
        email: email.trim(),
        password,
      });
      setStoredSession({
        accessToken: tokens.access_token,
        refreshToken: tokens.refresh_token,
        user: tokens.user,
      });
      router.replace("/");
    } catch (err) {
      if (err instanceof NexusApiError) {
        setErrorMsg(err.message);
      } else {
        setErrorMsg("Authentication failed. Please try again.");
      }
    } finally {
      setPending(false);
    }
  }

  return (
    <div className="flex min-h-screen items-center justify-center bg-background p-4">
      <Card className="w-full max-w-md">
        <CardHeader className="space-y-2">
          <div className="flex items-center gap-2.5">
            <div className="flex h-8 w-8 items-center justify-center rounded-md border border-sky-500/40 bg-sky-500/15 text-sky-400">
              <GitBranch className="h-4 w-4" />
            </div>
            <div>
              <CardTitle className="text-base font-semibold">NEXUS</CardTitle>
              <CardDescription>
                Developer Reliability &amp; Observability Platform
              </CardDescription>
            </div>
          </div>
          <div className="flex gap-2 pt-2">
            <Button
              type="button"
              size="sm"
              variant={mode === "login" ? "primary" : "secondary"}
              onClick={() => {
                setMode("login");
                setErrorMsg(null);
              }}
            >
              Sign In
            </Button>
            <Button
              type="button"
              size="sm"
              variant={mode === "register" ? "primary" : "secondary"}
              onClick={() => {
                setMode("register");
                setErrorMsg(null);
              }}
            >
              Create Account
            </Button>
          </div>
        </CardHeader>

        <CardContent>
          <form onSubmit={handleSubmit} className="space-y-3 text-xs">
            {mode === "register" && (
              <div>
                <label
                  htmlFor="full-name"
                  className="mb-1 block text-mutedForeground"
                >
                  Full Name
                </label>
                <input
                  id="full-name"
                  type="text"
                  required
                  value={fullName}
                  onChange={(e) => setFullName(e.target.value)}
                  placeholder="Ada Lovelace"
                  className="h-9 w-full rounded-md border border-borderSubtle bg-background px-3 text-foreground"
                />
              </div>
            )}

            <div>
              <label htmlFor="email" className="mb-1 block text-mutedForeground">
                Email
              </label>
              <input
                id="email"
                type="email"
                required
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                placeholder="operator@nexus.local"
                className="h-9 w-full rounded-md border border-borderSubtle bg-background px-3 text-foreground"
              />
            </div>

            <div>
              <label
                htmlFor="password"
                className="mb-1 block text-mutedForeground"
              >
                Password
              </label>
              <input
                id="password"
                type="password"
                required
                minLength={8}
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                placeholder="Minimum 8 characters"
                className="h-9 w-full rounded-md border border-borderSubtle bg-background px-3 text-foreground"
              />
            </div>

            {errorMsg && (
              <p
                role="alert"
                className="rounded border border-red-500/30 bg-red-500/10 px-3 py-2 text-red-400"
              >
                {errorMsg}
              </p>
            )}

            <Button
              type="submit"
              variant="primary"
              className="w-full"
              disabled={pending}
            >
              {pending
                ? "Authenticating..."
                : mode === "login"
                  ? "Sign In"
                  : "Register & Sign In"}
            </Button>
          </form>
        </CardContent>
      </Card>
    </div>
  );
}


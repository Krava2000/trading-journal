"use client";
import { Suspense, useEffect, useState } from "react";
import { useSearchParams } from "next/navigation";
import Link from "next/link";
import api from "@/lib/api";

function VerifyEmailContent() {
  const searchParams = useSearchParams();
  const token = searchParams.get("token");
  const [status, setStatus] = useState<"loading" | "success" | "error">("loading");

  useEffect(() => {
    if (!token) { setStatus("error"); return; }
    api.get(`/auth/verify-email?token=${token}`)
      .then(() => setStatus("success"))
      .catch(() => setStatus("error"));
  }, [token]);

  return (
    <div className="min-h-screen bg-[#0a0a0f] text-gray-100 flex items-center justify-center">
      <div className="text-center max-w-md px-6">
        <div className="w-12 h-12 rounded-xl bg-gradient-to-br from-blue-500 to-violet-600 flex items-center justify-center text-white text-xl font-bold mx-auto mb-6">T</div>
        {status === "loading" && <p className="text-gray-400">Verifying your email...</p>}
        {status === "success" && (
          <>
            <h1 className="text-2xl font-bold mb-2">Email verified!</h1>
            <p className="text-gray-400 mb-6">Your account is now active. You can start using TradeLens.</p>
            <Link href="/login" className="px-6 py-3 bg-blue-600 hover:bg-blue-700 rounded-xl font-semibold transition-colors inline-block">
              Go to Login
            </Link>
          </>
        )}
        {status === "error" && (
          <>
            <h1 className="text-2xl font-bold mb-2">Verification failed</h1>
            <p className="text-gray-400 mb-6">The link is invalid or expired. Please request a new one.</p>
            <Link href="/login" className="px-6 py-3 bg-blue-600 hover:bg-blue-700 rounded-xl font-semibold transition-colors inline-block">
              Go to Login
            </Link>
          </>
        )}
      </div>
    </div>
  );
}

export default function VerifyEmailPage() {
  return (
    <Suspense fallback={
      <div className="min-h-screen bg-[#0a0a0f] text-gray-100 flex items-center justify-center">
        <p className="text-gray-400">Loading...</p>
      </div>
    }>
      <VerifyEmailContent />
    </Suspense>
  );
}

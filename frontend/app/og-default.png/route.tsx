import { ImageResponse } from "next/og";

export const runtime = "edge";

export async function GET() {
  return new ImageResponse(
    (
      <div
        style={{
          width: "100%",
          height: "100%",
          display: "flex",
          flexDirection: "column",
          alignItems: "center",
          justifyContent: "center",
          backgroundColor: "#0a0a0f",
          color: "#fff",
          fontFamily: "sans-serif",
        }}
      >
        <div
          style={{
            display: "flex",
            alignItems: "center",
            gap: "16px",
            marginBottom: "32px",
          }}
        >
          <svg width="48" height="48" viewBox="0 0 28 28" fill="none">
            <rect width="28" height="28" rx="6" fill="#2563eb" />
            <path d="M7 14L12 19L21 10" stroke="white" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round" />
          </svg>
          <span style={{ fontSize: "48px", fontWeight: 700 }}>DnevnikTrade</span>
        </div>
        <div
          style={{
            fontSize: "24px",
            color: "#9ca3af",
            textAlign: "center",
            maxWidth: "600px",
          }}
        >
          Дневник трейдера с AI-анализом
        </div>
      </div>
    ),
    {
      width: 1200,
      height: 630,
    }
  );
}

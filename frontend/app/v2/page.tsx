import LandingClientV2 from "../LandingClientV2";

export const metadata = {
  robots: { index: false, follow: false },
  title: "DnevnikTrade · v2 preview",
};

export default function LandingV2Page() {
  return <LandingClientV2 />;
}

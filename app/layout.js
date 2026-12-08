import "./globals.css";

export const metadata = {
  title: "Kawa Trust",
  description: "Uganda Digital Trust Workspace",
};

export default function RootLayout({ children }) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}

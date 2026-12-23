import Link from 'next/link';

export default function NotFound(): React.JSX.Element {
  return (
    <main className="flex flex-1 flex-col items-center justify-center gap-4">
      <h1 className="text-2xl font-semibold">Page not found</h1>
      <Link
        href="/"
        className="min-h-11 content-center text-sm font-medium underline underline-offset-4 focus-visible:outline-2 focus-visible:outline-offset-2"
      >
        Go home
      </Link>
    </main>
  );
}

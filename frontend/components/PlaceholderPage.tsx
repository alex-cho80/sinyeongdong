/** Stand-in for admin screens that later tasks replace. Keep the route, swap the body. */
export function PlaceholderPage({ title }: { title: string }) {
  return (
    <section aria-labelledby="page-title">
      <h1 id="page-title" className="text-2xl font-semibold">
        {title}
      </h1>
      <p className="mt-2 text-muted-foreground">준비 중</p>
    </section>
  );
}

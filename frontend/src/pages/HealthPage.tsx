import { useQuery } from '@tanstack/react-query'
import { API_URL, fetchHealth } from '@/api/client'
import { Badge } from '@/components/ui/badge'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'

export default function HealthPage() {
  const { data, error, isPending } = useQuery({
    queryKey: ['health'],
    queryFn: fetchHealth,
    refetchInterval: 10_000,
  })

  return (
    <main className="mx-auto max-w-xl p-8">
      <h1 className="mb-6 text-2xl font-semibold">System health</h1>
      <Card>
        <CardHeader>
          <CardTitle className="flex items-center gap-3">
            API
            {isPending && <Badge variant="secondary">checking…</Badge>}
            {error && <Badge variant="destructive">unreachable</Badge>}
            {data && (
              <Badge variant={data.status === 'ok' ? 'default' : 'destructive'}>
                {data.status}
              </Badge>
            )}
          </CardTitle>
        </CardHeader>
        <CardContent>
          {error && (
            <p className="text-sm text-muted-foreground">
              Could not reach {API_URL}. Is the API running?
            </p>
          )}
          {data && (
            <ul className="divide-y">
              {Object.entries(data.checks).map(([name, check]) => (
                <li key={name} className="flex items-center justify-between py-2">
                  <span className="capitalize">{name}</span>
                  <span className="text-sm text-muted-foreground">
                    {check.ok ? `ok · ${check.latency_ms} ms` : 'down'}
                  </span>
                </li>
              ))}
            </ul>
          )}
        </CardContent>
      </Card>
    </main>
  )
}

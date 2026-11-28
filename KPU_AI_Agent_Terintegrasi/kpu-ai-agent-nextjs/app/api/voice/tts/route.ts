import { NextRequest, NextResponse } from 'next/server';
import { callFastAPIBinary, checkRequestOrigin, parseJsonBody } from '@/lib/backend';
export const runtime = 'nodejs';
export const maxDuration = 60;
export async function POST(request: NextRequest) {
  const denied = checkRequestOrigin(request); if (denied) return denied;
  const data = await parseJsonBody(request);
  const text = data && typeof data === 'object' ? (data as Record<string, unknown>).text : null;
  if (typeof text !== 'string' || !text.trim() || text.length > 20000) {
    return NextResponse.json({ error: 'Teks yang akan dibacakan tidak valid.' }, { status: 400 });
  }
  return callFastAPIBinary(request, '/api/v1/voice/tts', JSON.stringify({ text }), 'application/json');
}

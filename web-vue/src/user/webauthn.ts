import type { PasskeyAssertionOptions, PasskeyRegistrationOptions } from './types'

function b64urlToBytes(value: string): Uint8Array<ArrayBuffer> {
  const raw = value.replace(/-/g, '+').replace(/_/g, '/')
  const padded = raw + '='.repeat((4 - (raw.length % 4)) % 4)
  const binary = atob(padded)
  const bytes = new Uint8Array(binary.length)
  for (let i = 0; i < binary.length; i += 1) bytes[i] = binary.charCodeAt(i)
  return bytes
}

function bufferToB64url(value: ArrayBuffer): string {
  const bytes = new Uint8Array(value)
  let binary = ''
  for (let i = 0; i < bytes.length; i += 1) binary += String.fromCharCode(bytes[i])
  return btoa(binary).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '')
}

export function passkeySupported(): boolean {
  return typeof window !== 'undefined'
    && typeof window.PublicKeyCredential !== 'undefined'
    && !!navigator.credentials
}

export interface PasskeyCredentialPayload {
  id: string
  rawId?: string
  type?: string
  transports?: string[]
  response: Record<string, string>
}

export async function createPasskeyCredential(
  options: PasskeyRegistrationOptions,
): Promise<PasskeyCredentialPayload> {
  if (!passkeySupported()) throw new Error('当前浏览器不支持通行密钥（WebAuthn）')
  const publicKey: PublicKeyCredentialCreationOptions = {
    challenge: b64urlToBytes(options.challenge),
    rp: { id: options.rp_id, name: options.rp_name },
    user: {
      id: b64urlToBytes(options.user_id),
      name: options.user_name,
      displayName: options.user_display_name,
    },
    pubKeyCredParams: [{ type: 'public-key', alg: -7 }],
    timeout: options.timeout ?? 60000,
    attestation: 'none',
    authenticatorSelection: {
      residentKey: 'preferred',
      userVerification: 'preferred',
    },
    excludeCredentials: (options.exclude_credentials || []).map((item) => ({
      type: 'public-key' as const,
      id: b64urlToBytes(item.id),
      transports: (item.transports || []) as AuthenticatorTransport[],
    })),
  }
  const credential = await navigator.credentials.create({ publicKey })
  if (!credential) throw new Error('未创建通行密钥')
  const publicKeyCredential = credential as PublicKeyCredential
  const response = publicKeyCredential.response as AuthenticatorAttestationResponse
  const transports = typeof response.getTransports === 'function' ? response.getTransports() : []
  return {
    id: publicKeyCredential.id,
    rawId: bufferToB64url(publicKeyCredential.rawId),
    type: publicKeyCredential.type,
    transports,
    response: {
      clientDataJSON: bufferToB64url(response.clientDataJSON),
      attestationObject: bufferToB64url(response.attestationObject),
    },
  }
}

export async function getPasskeyAssertion(
  options: PasskeyAssertionOptions,
): Promise<PasskeyCredentialPayload> {
  if (!passkeySupported()) throw new Error('当前浏览器不支持通行密钥（WebAuthn）')
  const publicKey: PublicKeyCredentialRequestOptions = {
    challenge: b64urlToBytes(options.challenge),
    rpId: options.rp_id,
    timeout: options.timeout ?? 60000,
    allowCredentials: (options.allow_credentials || []).map((item) => ({
      type: 'public-key' as const,
      id: b64urlToBytes(item.id),
      transports: (item.transports || []) as AuthenticatorTransport[],
    })),
    userVerification: 'preferred',
  }
  const credential = await navigator.credentials.get({ publicKey })
  if (!credential) throw new Error('未选择通行密钥')
  const publicKeyCredential = credential as PublicKeyCredential
  const response = publicKeyCredential.response as AuthenticatorAssertionResponse
  return {
    id: publicKeyCredential.id,
    rawId: bufferToB64url(publicKeyCredential.rawId),
    type: publicKeyCredential.type,
    response: {
      clientDataJSON: bufferToB64url(response.clientDataJSON),
      authenticatorData: bufferToB64url(response.authenticatorData),
      signature: bufferToB64url(response.signature),
      ...(response.userHandle ? { userHandle: bufferToB64url(response.userHandle) } : {}),
    },
  }
}

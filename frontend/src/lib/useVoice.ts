import { useEffect, useRef, useState } from 'react'

type Recognition = {
  lang: string
  continuous: boolean
  interimResults: boolean
  onresult: ((event: {
    results: ArrayLike<ArrayLike<{ transcript: string }>>
  }) => void) | null
  onerror: (() => void) | null
  onend: (() => void) | null
  start(): void
  stop(): void
  abort(): void
}

type SpeechWindow = Window & {
  SpeechRecognition?: new () => Recognition
  webkitSpeechRecognition?: new () => Recognition
}

export function useVoice() {
  const browser = window as SpeechWindow
  const RecognitionAPI =
    browser.SpeechRecognition ?? browser.webkitSpeechRecognition

  const canListen = !!RecognitionAPI
  const canSpeak = 'speechSynthesis' in window &&
    'SpeechSynthesisUtterance' in window

  const recognition = useRef<Recognition | null>(null)
  const playback = useRef<SpeechSynthesisUtterance | null>(null)

  const [listening, setListening] = useState(false)
  const [speaking, setSpeaking] = useState(false)
  const [error, setError] = useState('')

  function stopListening() {
    const current = recognition.current
    recognition.current = null
    if (current) {
      current.onresult = null
      current.onerror = null
      current.onend = null
      current.abort()
    }
    setListening(false)
  }

  function stopSpeaking() {
    playback.current = null
    if (canSpeak) window.speechSynthesis.cancel()
    setSpeaking(false)
  }

  function listen(onText: (text: string) => void) {
    if (!RecognitionAPI || recognition.current) return
    stopSpeaking()
    setError('')

    const current = new RecognitionAPI()
    current.lang = 'en-IN'
    current.continuous = false
    current.interimResults = false
    recognition.current = current

    current.onresult = event => {
      if (recognition.current !== current) return
      const text = Array.from(event.results)
        .map(result => result[0]?.transcript ?? '')
        .join(' ').trim()
      if (text) onText(text)
    }

    current.onerror = () => {
      if (recognition.current !== current) return
      setError('Voice input unavailable. Check microphone permission or type instead.')
      stopListening()
    }

    current.onend = () => {
      if (recognition.current !== current) return
      recognition.current = null
      setListening(false)
    }

    try {
      current.start()
      setListening(true)
    } catch {
      stopListening()
      setError('Unable to start voice input.')
    }
  }

  function speak(text: string) {
    if (!canSpeak || !text.trim()) return
    stopListening()
    stopSpeaking()
    setError('')

    const utterance = new SpeechSynthesisUtterance(text)
    utterance.lang = 'en-IN'
    utterance.rate = 1
    playback.current = utterance

    utterance.onend = () => {
      if (playback.current !== utterance) return
      playback.current = null
      setSpeaking(false)
    }

    utterance.onerror = () => {
      if (playback.current !== utterance) return
      playback.current = null
      setSpeaking(false)
      setError('Voice playback unavailable.')
    }

    try {
      setSpeaking(true)
      window.speechSynthesis.speak(utterance)
    } catch {
      stopSpeaking()
      setError('Unable to play voice response.')
    }
  }

  useEffect(() => {
    return () => {
      const current = recognition.current
      recognition.current = null
      if (current) {
        current.onresult = null
        current.onerror = null
        current.onend = null
        current.abort()
      }
      playback.current = null
      if (canSpeak) window.speechSynthesis.cancel()
    }
  }, [canSpeak])

  return {
    canListen, canSpeak, listening, speaking, error,
    listen, speak, stopListening, stopSpeaking,
  }
}

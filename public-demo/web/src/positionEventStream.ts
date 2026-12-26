const positionSessionId = crypto.randomUUID();
let positionSequence = 0;

export function nextPositionEventId(): string {
  positionSequence += 1;
  return `position:${positionSessionId}:${positionSequence}`;
}

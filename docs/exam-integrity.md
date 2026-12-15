# Exam integrity

In Exam Management, open **Schedule and settings** and find **Exam Integrity & Proctoring**. Staff can enable tab visibility detection, include browser focus changes, and choose a threshold of 1–20 counted cycles for automatic submission. The default keeps existing tab logging and leaves automatic submission disabled. Publishing freezes these settings in the exam version.

Staff can also require fullscreen, camera access, or microphone access before starting. These options default to off. Candidates explicitly run enabled device checks before starting, and QAssess closes the device streams immediately after checking access. The fullscreen request runs from the Start assessment button before the timer starts. These checks depend on browser permissions.

Candidates see the threshold before they start. QAssess pairs a departure and return with the same event ID and counts each distinct completed cycle once, including cycles sent together. At the threshold the server saves answers from the request before submitting through the usual grading flow. Attempts past the deadline are submitted by the deadline rule first.

Staff can see the counted events and submission reason in the evaluation detail. Browser-reported events can reflect ordinary focus changes and can be missed when the browser closes or goes offline. Treat them as review signals.

The optional **Live integrity monitoring** panel on Evaluations refreshes every five seconds while open. It shows active opted-in attempts, deadlines, and focus event counts to authorized evaluators. Candidates are told before starting when this is enabled.

The current camera and microphone checks validate device access before starting. Continuous face or audio detection and snapshot storage and retention are pending.

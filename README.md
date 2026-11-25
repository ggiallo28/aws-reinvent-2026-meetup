# aws-reinvent-2026-meetup

Demo for the AWS re:Invent 2026 meetup session **Move Agent Rules Out of the Prompt**.

A prompt is a request, not a control. This repository shows an AI agent on AWS that is stopped by its architecture instead of by its prompt:

- Cedar policies at the gateway decide which tool calls the agent may make, based on the input and on who is calling.
- Dogwood policies at the gateway decide based on what the agent already did in the session, such as order and volume.
- The databases behind the tools enforce their own rules, as long as the identity of the user reaches them.

## Status

Work in progress. The specs, the implementation and the deployment steps will be added here as they are ready.

## License

[MIT](LICENSE)

/** Never expose synthetic preview in production or without explicit local opt-in. */
export function independentReviewPreviewEnabled(environment: string | undefined, flag: string | undefined): boolean {
    return environment === 'development' && flag === '1';
}

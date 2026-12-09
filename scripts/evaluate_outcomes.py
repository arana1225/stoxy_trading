from services.learning.outcome_evaluator import evaluate_due_predictions

if __name__ == "__main__":
    evaluated, correct = evaluate_due_predictions()
    print(f"Evaluated: {evaluated}, Correct: {correct}")
